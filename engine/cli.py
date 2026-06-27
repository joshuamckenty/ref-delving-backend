"""Delving Engine CLI
Generates Deltas from a pair of input files
"""
import click
from engine import DelveWorkbook
import json


@click.command()
@click.argument("left_file", type=str)
@click.argument("right_file", type=str)
@click.argument("output", type=click.File("wb"))
def cli(left_file, right_file, output):
    """Runs the underlying delving delta engine
    """
    left = DelveWorkbook(left_file)
    right = DelveWorkbook(right_file)
    output.write(json.dumps(left.calculate_delta(right), indent=4).encode())


if __name__ == '__main__':
    cli()
