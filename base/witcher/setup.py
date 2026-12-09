from setuptools import setup

setup(
    name='witcher',
    version='0.0.6.20a240',
    description="Launcher script for automated web application phuzzing",
    packages=['witcher'],
    # Only tqdm is required at import time.  The MySQL client (S34) and the
    # HTTP helpers are optional and live behind extras so a clean venv can run
    # `pip install -e .` without pulling unused dependencies.
    install_requires=['tqdm>=4.60'],
    extras_require={
        'http': ['requests>=2.20'],
        'db': ['pymysql>=1.0'],
    },
    python_requires='>=3.6',
)
