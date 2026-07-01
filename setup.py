from setuptools import setup, find_packages

with open("requirements.txt") as f:
    install_requires = f.read().strip().split("\n")

# get version from __version__ variable in email_sequencer/__init__.py
from email_sequencer import __version__ as version

setup(
    name="email_sequencer",
    version=version,
    description="Automated, LLM-personalized cold-email sequencer sending through Gmail via the Gmail API.",
    author="Anyway Labs",
    author_email="mn@anywaylabs.ai",
    packages=find_packages(),
    zip_safe=False,
    include_package_data=True,
    install_requires=install_requires,
)
