from dataclasses import dataclass
import os
import logging
import argparse
import time

from src import bdmvkey, environment

env_dir = os.path.dirname(os.path.abspath(__file__))
env = environment.get_environment_config(env_dir)

argparser = argparse.ArgumentParser(description="Scan and identify all BDMVs, checking for conflicting identifiers")
argparser.add_argument("--type", help="Check for only a specific type of key: Name Only, Unit_Key_RO.inf, BDMV")
argparser.add_argument("--verbose", action="store_true", help="Show extra output, including from sub commands")
arguments = argparser.parse_args()
logging.basicConfig(level=(logging.DEBUG if arguments.verbose else logging.INFO), format="%(asctime)s %(levelname)s %(message)s")

@dataclass(frozen=True)
class SeenBdmvKey:
    path: str
    key: bdmvkey.BdmvKey
    key_label: str

start_time = time.perf_counter()
seen = dict[str, list[SeenBdmvKey]]()

for path, directories, files in os.walk(env.source_directory):
    if "BDMV" in directories: directories.clear()
    bdmv_keys = bdmvkey.identify_bdmv_path(os.path.basename(path), path)
    for bdmv_key, key_label in bdmv_keys.items():
        if (key_label == "Name Only" if arguments.type is None else key_label != arguments.type): continue
        logging.debug("%s (%s) = %s", path, key_label, bdmv_key.identifier())
        seen.setdefault(bdmv_key.identifier(), []).append(SeenBdmvKey(path, bdmv_key, key_label))

logging.info("Scanned in %fs", time.perf_counter() - start_time)

for seen_keys in seen.values():
    if len(seen_keys) <= 1: continue
    seen_display = ["%s (%s)" % (seen.path, seen.key_label) for seen in sorted(seen_keys, key=lambda seen: seen.path)]
    logging.info("Conflicting identifiers found:\n%s", "\n".join(seen_display))
