import logging
import re
from contextvars import ContextVar
from ctypes import c_long
from typing import Dict

import yappi
from yappi import YFuncStats

_yappi_ctx_tag: ContextVar[int] = ContextVar('_yappi_ctx_tag', default=-1)


def _get_context_tag() -> int:
    return _yappi_ctx_tag and _yappi_ctx_tag.get() or -1


old_factory = logging.getLogRecordFactory()


def record_factory(*args, **kwargs):
    record = old_factory(*args, **kwargs)
    record.ctx = _get_context_tag()
    return record


logging.setLogRecordFactory(record_factory)


class ServerTimingMiddleware:
    """Timing middleware for ASGI HTTP applications

    The resulting profiler data will be returned through the standard
    `Server-Timing` header for all requests.

    Args:
        app (ASGI v3 callable): An ASGI application

        calls_to_track (Dict[str,str]): A dict of qualified function names
            keyed by desired output metric name.

            Metric names must consist of a single rfc7230 token
            and qualified function names can be obtained with
            `my_function.__qualname__` for both functions and coroutines.

    .. _Server-Timing sepcification:
        https://w3c.github.io/server-timing/#the-server-timing-header-field
    """

    def __init__(self, app, calls_to_track: Dict[str, str]):
        for metric_name in calls_to_track.keys():
            # https://httpwg.org/specs/rfc7230.html#rule.token.separators
            # USASCII (7 bits), only visible characters (no non-printables or space), no double-quote or delimiter
            if not metric_name.isascii() or not metric_name.isprintable() or re.search(r'[ "(),/:;<=>?@\[\\\]{}]', metric_name) is not None:
                # TODO: length == 0
                raise ValueError('"{}" contains an invalid character for a Server-Timing metric name'.format(metric_name))

        self.app = app
        self.calls_to_track = calls_to_track

        yappi.set_tag_callback(_get_context_tag)
        yappi.set_clock_type("wall")

        # TODO: Schedule some kind of periodic profiler cleanup with clear_stats()
        yappi.start()

    async def __call__(self, scope, receive, send):
        ctx_tag = id(scope)
        # Longs on Windows are only 32 bits, but memory adresses on 64 bit python are 64 bits
        ctx_tag = abs(c_long(ctx_tag).value)  # Ensure it fits inside a long, truncating if necessary
        _yappi_ctx_tag.set(ctx_tag)

        def wrapped_send(response):
            if response['type'] == 'http.response.start':
                # yappi.get_func_stats(tag=ctx_tag).sort('ttot', sort_order="asc").debug_print()

                tracked_stats: Dict[str, YFuncStats] = {
                    name: yappi.get_func_stats(tag=ctx_tag, filter_callback=lambda x: call_to_track in x.name)
                    for name, call_to_track in self.calls_to_track.items()
                }

                server_timing = [
                    f"{name};dur={(stats.pop().ttot * 1000):.3f}".encode('ascii')
                    for name, stats in tracked_stats.items()
                    if not stats.empty()
                ]

                db_read_tx = yappi.get_func_stats(tag=ctx_tag, filter_callback=lambda x: 'Session.execute_read' in x.name)
                db_read_count = 0
                if not db_read_tx.empty():
                    db_read_line = db_read_tx.pop()
                    db_read_count = db_read_line.ncall
                timing_line = server_timing and b','.join(server_timing) or ''
                logging.info(f"DB Read Count: {db_read_count} {timing_line}")
                # print(f"DB Read Count: {db_read_count}", end=" | ")

                if server_timing:
                    response['headers'].append([b"server-timing", timing_line])

            return send(response)

        await self.app(scope, receive, wrapped_send)
