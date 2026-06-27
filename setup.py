from setuptools import setup

setup(
    name='delving-core',
    version='0.0.1',  # deprecated file!
    py_modules=['engine', 'api'],
    install_requires=[
        'Click',
        'base64io',
        'bidict',
        'blake3',
        'cryptography',
        'datasketch',
        'fuzzywuzzy',
        'Levenshtein',
        'longest-increasing-subsequence',
        'openpyxl',
        'rule-engine',
        'shortuuid'
    ],
    entry_points={
        'console_scripts': [
            'delve = engine.cli:cli',
        ],
    },
)
