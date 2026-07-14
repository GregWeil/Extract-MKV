from dataclasses import dataclass
import os
import logging
import argparse

from src import bdmvkey, environment

env_dir = os.path.dirname(os.path.abspath(__file__))
env = environment.get_environment_config(env_dir)

argparser = argparse.ArgumentParser(description="Scan and identify all BDMVs, checking for conflicting identifiers")
argparser.add_argument("source", help="The source to get identifiers for, can be either a path or name")
argparser.add_argument("--verbose", action="store_true", help="Show extra output, including from sub commands")
arguments = argparser.parse_args()
logging.basicConfig(level=(logging.DEBUG if arguments.verbose else logging.INFO), format="%(asctime)s %(levelname)s %(message)s")

def print_path(path):
    logging.info("%s", path)
    bdmv_keys = bdmvkey.identify_bdmv_path(os.path.basename(path), path)
    for key, label in bdmv_keys.items():
        logging.info("%s: %s", label, key.identifier())

source_path = os.path.join(os.path.curdir, arguments.source)
if os.path.exists(source_path):
    print_path(source_path)
else:
    found = False
    for path, directories, files in os.walk(env.source_directory):
        if "BDMV" in directories:
            if os.path.basename(path) == arguments.source:
                print_path(path)
                found = True
            directories.clear()
        elif arguments.source in files:
            print_path(os.path.join(path, arguments.source))
            found = True
    if not found:
        logging.info("Did not find %s", arguments.source)
