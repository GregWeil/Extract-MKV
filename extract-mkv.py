from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from difflib import SequenceMatcher
import os
import re
import json
import logging
import argparse
import tempfile
import xml.etree.ElementTree as xml

from src import bdmvinfo, bdmvkey, command, config, environment

env_dir = os.path.dirname(os.path.abspath(__file__))
env = environment.get_environment_config(env_dir)

def normalize_selection(item: str) -> str:
    return re.sub(r'[^a-zA-Z1-90]+', r'', item).lower()

argparser = argparse.ArgumentParser(description="MKV Extractor")
argparser.add_argument("selection", help="Comma separated configuration keys, or ALL to export everything")
argparser.add_argument("--force", action="store_true", help="Extract an mkv even if the destination file already exists")
argparser.add_argument("--verbose", action="store_true", help="Show extra output, including from sub commands")
arguments = argparser.parse_args()
selection = set(map(normalize_selection, arguments.selection.split(",")))
force = bool(arguments.force)
verbose = bool(arguments.verbose)
logging.basicConfig(level=(logging.DEBUG if verbose else logging.INFO), format="%(asctime)s %(levelname)s %(message)s")

def sanitize(value):
    value = re.sub(r'(^|[\s\.\\/])"([^\s"](?:[^"]*[^\s"])?)"([\s\.\\/\:]|$)', r'\1“\2”\3', value).replace('"','＂')
    value = value.replace('?', '？').replace(':', '꞉').replace('*', '✳').replace('|', '⏐')
    return value.replace('<', '＜').replace('>', '＞').replace('/','⧸').replace('\\', '⧹')

def get_config_display_name(output_config: config.OutputConfig):
    name = output_config.name
    if output_config.year is not None:
        name = "%s (%i)" % (name, output_config.year)
    if output_config.season is not None:
        name = "%s S%02i" % (name, output_config.season)
        if output_config.episode is not None:
            name = "%sE%02i" % (name, output_config.episode)
            if output_config.episode_title:
                name = "%s %s" % (name, output_config.episode_title)
    if output_config.extra_title:
        name = "%s - %s" % (name, output_config.extra_title)
    if output_config.version:
        name = "%s - %s" % (name, output_config.version)
    if output_config.three_d:
        name = "%s - 3D" % (name)
    return name

def get_config_output_root(output_config: config.OutputConfig):
    name = sanitize(output_config.name)
    if output_config.year is not None:
        name = "%s (%i)" % (name, output_config.year)
    return os.path.join(env.target_directory, *output_config.path, name)

def get_config_output_path(output_config: config.OutputConfig):
    subpath = ""
    filename = sanitize(output_config.name)
    if output_config.year is not None:
        filename = "%s (%i)" % (filename, output_config.year)
    if output_config.season is not None:
        subpath = os.path.join(subpath, "Season %02i" % output_config.season)
        filename = "%s S%02i" % (sanitize(output_config.name), output_config.season)
        if output_config.episode is not None:
            filename = "%sE%02i" % (filename, output_config.episode)
            if output_config.episode_title:
                filename = "%s %s" % (filename, sanitize(output_config.episode_title))
    if output_config.extra_title:
        filename = sanitize(output_config.extra_title)
        subpath = os.path.join(subpath, output_config.extra_type)
    if output_config.version:
        filename = "%s - %s" % (filename, sanitize(output_config.version))
    if output_config.three_d:
        filename = "%s - 3D.%s" % (filename, sanitize(output_config.three_d))
    extension = ".mkv"
    if output_config.three_d:
        extension = ".mk3d"
    elif output_config.video_streams:
        extension = ".mkv"
    elif output_config.audio_streams:
        extension = ".mka"
    elif output_config.subtitle_streams:
        extension = ".mks"
    return os.path.join(get_config_output_root(output_config), subpath, filename + extension)

@dataclass(kw_only=True)
class MkvTrackInfo:
    id: int
    type: str
    stereo_mode: int | None

type TrackMapping = Mapping[config.StreamSourceKey, MkvTrackInfo]

def stream_source_title_keys(source_keys: Iterable[config.StreamSourceKey]):
    return tuple(source.title for source in source_keys)

def map_bdmv_title_streams(title_key: bdmvkey.BdmvTitleKey, stream_type: str, bdmv_streams: Iterable[int], bdmv_derived: Iterable[int],
                           bdmv_to_file: Mapping[int, MkvTrackInfo]):
    config_to_file: TrackMapping = {}
    actual_bdmv_streams = sorted(i for i in bdmv_streams if i not in bdmv_derived)
    for config_id, bdmv_id in enumerate(actual_bdmv_streams):
        if bdmv_id not in bdmv_to_file: continue
        source_key = config.StreamSourceKey(title=title_key, type=stream_type, index=config_id, derived=False)
        config_to_file[source_key] = bdmv_to_file[bdmv_id]
        derived_id = bdmv_id + 1
        if derived_id in bdmv_to_file and derived_id in bdmv_streams and derived_id in bdmv_derived:
            derived_key = config.StreamSourceKey(title=title_key, type=stream_type, index=config_id, derived=True)
            config_to_file[derived_key] = bdmv_to_file[derived_id]
    return config_to_file

def map_bdmv_title_file(title_key: bdmvkey.BdmvTitleKey, title_info: bdmvinfo.BdmvTitleInfo, title_file: str):
    logging.debug("Streams for %s %s: video=%r audio=%r subtitle=%r derived=%r", title_key.bdmv.name, title_key.title,
        title_info.video_streams, title_info.audio_streams, title_info.subtitle_streams, title_info.derived_streams)
    file_info = json.loads(command.exec_mkvmerge(["-J", title_file], env, verbose))
    first_bdmv_id_by_type = {
        "video": min(title_info.video_streams, default=None),
        "audio": min(title_info.audio_streams, default=None),
        "subtitles": min(title_info.subtitle_streams, default=None),
    }
    first_file_number_by_type = {
        "video": min([int(track["properties"]["number"]) for track in file_info["tracks"] if track["type"] == "video"], default=None),
        "audio": min([int(track["properties"]["number"]) for track in file_info["tracks"] if track["type"] == "audio"], default=None),
        "subtitles": min([int(track["properties"]["number"]) for track in file_info["tracks"] if track["type"] == "subtitles"], default=None),
    }
    bdmv_to_file: Mapping[int, MkvTrackInfo] = {}
    for track in file_info["tracks"]:
        type = str(track["type"])
        bdmv_id = int(track["properties"]["number"]) + (first_bdmv_id_by_type[type] - first_file_number_by_type[type])
        file_id = int(track["id"])
        stereo_mode = int(track["properties"]["stereo_mode"]) if "stereo_mode" in track["properties"] else None
        bdmv_to_file[bdmv_id] = MkvTrackInfo(id=file_id, type=type, stereo_mode=stereo_mode)
    config_to_file: TrackMapping = {}
    config_to_file.update(map_bdmv_title_streams(title_key, "video", title_info.video_streams, title_info.derived_streams, bdmv_to_file))
    config_to_file.update(map_bdmv_title_streams(title_key, "audio", title_info.audio_streams, title_info.derived_streams, bdmv_to_file))
    config_to_file.update(map_bdmv_title_streams(title_key, "subtitle", title_info.subtitle_streams, title_info.derived_streams, bdmv_to_file))
    return config_to_file

def extract_bdmv_title(bdmv: bdmvinfo.BdmvInfo, title: bdmvkey.BdmvTitleKey, output_directory: str):
    bdmv_title = bdmv.titles.get(title.title)
    if not bdmv_title:
        logging.critical("Did not find title %s in %s", title.title, bdmv.name)
        exit(1)
    logging.info("Extracting %s %s", bdmv.name, title.title)
    command.exec_makemkv(["mkv", "file:" + bdmv.path, bdmv_title.title_id, output_directory], env, verbose)
    output_file = os.path.join(output_directory, bdmv_title.output_file)
    if not os.path.isfile(output_file):
        logging.critical("Expected file %s to have been created", output_file)
        exit(1)
    track_mapping = map_bdmv_title_file(title, bdmv_title, output_file)
    return (output_file, track_mapping)

def scan_relative_title(bdmv: bdmvinfo.BdmvInfo, title: bdmvkey.BdmvTitleKey):
    file_path = os.path.normpath(os.path.join(bdmv.path, title.title))
    logging.info("Mapping %s", file_path)
    file_info = json.loads(command.exec_mkvmerge(["-J", file_path], env, verbose))
    first_track_id_by_type = {
        "video": min([int(track["id"]) for track in file_info["tracks"] if track["type"] == "video"], default=None),
        "audio": min([int(track["id"]) for track in file_info["tracks"] if track["type"] == "audio"], default=None),
        "subtitle": min([int(track["id"]) for track in file_info["tracks"] if track["type"] == "subtitles"], default=None),
    }
    track_mapping: TrackMapping = {}
    for track in file_info["tracks"]:
        track_type = "subtitle" if track["type"] == "subtitles" else str(track["type"])
        track_index = int(track["id"]) - first_track_id_by_type[track_type]
        track_key = config.StreamSourceKey(title=title, type=track_type, index=track_index, derived=False)
        stereo_mode = int(track["properties"]["stereo_mode"]) if "stereo_mode" in track["properties"] else None
        track_info = MkvTrackInfo(id=int(track["id"]), type=str(track["type"]), stereo_mode=stereo_mode)
        track_mapping[track_key] = track_info
    return (file_path, track_mapping)

def process_title(bdmv: bdmvinfo.BdmvInfo, title: bdmvkey.BdmvTitleKey, output_directory: str):
    title_file, track_mapping = (scan_relative_title(bdmv, title) if title.title.startswith("./")
                                    else extract_bdmv_title(bdmv, title, output_directory))
    if not title.split: return (title_file, track_mapping)
    logging.info("Splitting %s", title.split)
    title_name = os.path.splitext(os.path.basename(title_file))[0] + "[" + title.split + "]"
    split_ext = "-%03d.mkv" if title.split_index is not None else ".mkv"
    split_file = os.path.join(output_directory, sanitize(title_name) + split_ext)
    command.exec_mkvmerge(["--split", title.split, "-o", split_file, title_file], env, verbose)
    return (split_file % title.split_index, track_mapping) if title.split_index is not None else (split_file, track_mapping)

def validate_config_against_bdmvs(output_config: config.OutputConfig, images: Mapping[str, bdmvinfo.BdmvInfo]):
    desired_stream_sources = set([key for stream in output_config.all_streams() for key in stream.source])
    for stream_source in desired_stream_sources:
        bdmv = images.get(stream_source.title.bdmv.identifier())
        if not bdmv:
            logging.critical("Expected to have found %s", stream_source.title.bdmv.name)
            exit(1)
        if stream_source.title.title.startswith("./"):
            file_path = os.path.normpath(os.path.join(bdmv.path, stream_source.title.title))
            if not os.path.exists(file_path):
                logging.critical("Expected %s to exist", file_path)
                exit(1)
            if stream_source.derived:
                logging.critical("Derived tracks are not supported for file sources")
                exit(1)
            continue
        title = bdmv.titles.get(stream_source.title.title)
        if not title:
            logging.critical("Expected %s to have title %s", bdmv.name, stream_source.title.title)
            exit(1)
        streams = { "video": title.video_streams, "audio": title.audio_streams, "subtitle": title.subtitle_streams }[stream_source.type]
        actual_streams = sorted([i for i in streams if i not in title.derived_streams])
        if stream_source.index >= len(actual_streams):
            logging.critical("Expected %s %s to have %s stream %i, but there are only %i",
                bdmv.name, stream_source.title.title, stream_source.type, stream_source.index, len(actual_streams))
            exit(1)
        if stream_source.derived:
            derived_stream_index = actual_streams[stream_source.index] + 1
            if derived_stream_index not in streams or derived_stream_index not in title.derived_streams:
                logging.critical("Expected %s %s %s track %i to have a derived option",
                    bdmv.name, stream_source.title.title, stream_source.type, stream_source.index)
                exit(1)

def validate_config_against_file_mapping(output_config: config.OutputConfig, title: bdmvkey.BdmvTitleKey, track_mapping: TrackMapping):
    desired_streams = set([source for stream in output_config.all_streams() for source in stream.source if source.title == title])
    for stream in desired_streams:
        if stream not in track_mapping:
            logging.critical("Expected %s %s to have %s %s %i", stream.title.bdmv.name, stream.title.title,
                                stream.type, "derived track" if stream.derived else "track", stream.index)
            exit(1)
        if stream.type == "subtitle" and not stream.derived:
            derived_stream = config.StreamSourceKey(title=stream.title, type=stream.type, index=stream.index, derived=True)
            if derived_stream in track_mapping and derived_stream not in desired_streams:
                logging.warning("Derived %s track %i is not used in %s %s", derived_stream.type, derived_stream.index,
                                derived_stream.title.bdmv.name, derived_stream.title.title)

@dataclass(kw_only=True)
class SourceFileArgs:
    title_key: bdmvkey.BdmvTitleKey
    append: bool
    used_tracks: set[config.StreamSourceKey]
    args: list[str]

def reserve_source_track(title_files: Mapping[bdmvkey.BdmvTitleKey, tuple[str, TrackMapping]], source_files: list[SourceFileArgs],
                         source_key: config.StreamSourceKey, append: bool):
    title_file, track_mapping = title_files[source_key.title]
    track_index = track_mapping[source_key].id
    for source_index, source_args in enumerate(source_files):
        if source_key.title != source_args.title_key: continue
        if append != source_args.append: continue
        if source_key in source_args.used_tracks: continue
        source_args.used_tracks.add(source_key)
        return (source_index, track_index, source_args.args)
    source_args = SourceFileArgs(title_key=source_key.title, append=append, used_tracks=set(), args=[])
    source_args.used_tracks.add(source_key)
    source_files.append(source_args)
    return (len(source_files) - 1, track_index, source_args.args)


def write_nfo_file(output_config: config.OutputConfig):
    if not output_config.order: return
    order = "" if "aired" == output_config.order else output_config.order
    path = get_config_output_root(output_config)
    file = os.path.join(path, "tvshow.nfo")
    if os.path.exists(file):
        nfo_order = xml.parse(file).findtext("./displayorder")
        if nfo_order != order:
            logging.critical("Unable to write order=%s to %s, the file already exists", output_config.order, file)
            exit(1)
        logging.debug("Not writing order to %s because the file already has it", file)
        return
    logging.info("Writing nfo file to %s", file)
    root = xml.Element("tvshow")
    xml.SubElement(root, "displayorder").text = order
    nfo = xml.ElementTree(root)
    xml.indent(nfo)
    os.makedirs(path, exist_ok=True)
    nfo.write(file, encoding="UTF-8", xml_declaration=True, short_empty_elements=False)

def process_config(output_config: config.OutputConfig, images: Mapping[str, bdmvinfo.BdmvInfo]):
    display_name = get_config_display_name(output_config)
    logging.info("Processing %s", display_name)
    validate_config_against_bdmvs(output_config, images)
    write_nfo_file(output_config)
    with tempfile.TemporaryDirectory(prefix="ExtractMKV", suffix=sanitize(display_name), dir=env.temp_directory) as working_directory:
        title_files: Mapping[bdmvkey.BdmvTitleKey, tuple[str, TrackMapping]] = {}
        any_stereo_video = False
        for source_title in set(source.title for stream_config in output_config.all_streams() for source in stream_config.source):
            bdmv = images[source_title.bdmv.identifier()]
            source_file, track_mapping = process_title(bdmv, source_title, working_directory)
            logging.debug("Identified track mapping: %r", track_mapping)
            validate_config_against_file_mapping(output_config, source_title, track_mapping)
            title_files[source_title] = (source_file, track_mapping)
            any_stereo_video = any_stereo_video or any([track.stereo_mode for track in track_mapping.values() if track.type == "video"])
        source_files = list[SourceFileArgs]()
        track_order = list[str]()
        append_to = list[str]()
        for stream_config in output_config.all_streams():
            source_index, track_index, source_args = reserve_source_track(title_files, source_files, stream_config.source[0], False)
            track_order.append("%i:%i" % (source_index, track_index))
            if stream_config.name: source_args += ["--track-name", str(track_index) + ":" + stream_config.name]
            if stream_config.language: source_args += ["--language", str(track_index) + ":" + stream_config.language]
            if stream_config.default is not None: source_args += ["--default-track-flag", str(track_index) + ":" + ("1" if stream_config.default else "0")]
            if stream_config.forced is not None: source_args += ["--forced-display-flag", str(track_index) + ":" + ("1" if stream_config.forced else "0")]
            if stream_config.commentary is not None: source_args += ["--commentary-flag", str(track_index) + ":" + ("1" if stream_config.commentary else "0")]
            if stream_config.sync:
                sync = stream_config.sync
                if sync.divisor != 1: source_args += ["--sync", "%i:%i,%f/%f" % (track_index, sync.offset, sync.factor, sync.divisor)]
                elif sync.factor != 1: source_args += ["--sync", "%i:%i,%f" % (track_index, sync.offset, sync.factor)]
                else: source_args += ["--sync", "%i:%i" % (track_index, sync.offset)]
            if stream_config.cropping:
                crop = stream_config.cropping
                source_args += ["--cropping", "%i:%i,%i,%i,%i" % (track_index, crop.left, crop.top, crop.right, crop.bottom)]
            for append_source in stream_config.source[1:]:
                append_source_index, append_track_index, _ = reserve_source_track(title_files, source_files, append_source, True)
                append_to.append("%i:%i:%i:%i" % (append_source_index, append_track_index, source_index, track_index))
                source_index = append_source_index
                track_index = append_track_index
        args = list[str]()
        for source in source_files:
            if source.append: args.append("+")
            source_file, track_mapping = title_files[source.title_key]
            source_video = [track_mapping[key].id for key in source.used_tracks if key.type == "video"]
            args += ["--video-tracks", ",".join([str(track) for track in source_video])] if source_video else ["--no-video"]
            source_audio = [track_mapping[key].id for key in source.used_tracks if key.type == "audio"]
            args += ["--audio-tracks", ",".join([str(track) for track in source_audio])] if source_audio else ["--no-audio"]
            source_subtitle = [track_mapping[key].id for key in source.used_tracks if key.type == "subtitle"]
            args += ["--subtitle-tracks", ",".join([str(track) for track in source_subtitle])] if source_subtitle else ["--no-subtitles"]
            args += source.args
            args.append(source_file)
        args += ["--title", display_name]
        if track_order: args += ["--track-order", ",".join(track_order)]
        if append_to: args += ["--append-to", ",".join(append_to)]
        output_file = get_config_output_path(output_config)
        logging.info("Remuxing to %s", output_file)
        if output_config.three_d and not any_stereo_video:
            logging.warning("%s is marked as %s 3D but does not have stereo video", display_name, output_config.three_d)
        if any_stereo_video and not output_config.three_d:
            logging.warning("%s contains stereo video but is not marked as 3D", display_name)
        logging.debug("Remux args: %s", " ".join(args))
        command.exec_mkvmerge(["-o", output_file, *args], env, verbose)
    logging.info("Completed %s", display_name)

def get_all_config_source_bdmvs(output_config: config.OutputConfig):
    return set([source.title.bdmv for stream in output_config.all_streams() for source in stream.source])

outputs = list[config.OutputConfig]()
for config_path in env.config_paths:
    with open(config_path, encoding="utf8") as config_file:
        config_json = json.load(config_file)
        defaults = config_json.pop("", {})
        selected_file = normalize_selection(os.path.basename(config_path)) in selection
        for source, cfg in config_json.items():
            source_key = bdmvkey.parse_bdmv_key(source)
            selected_source = normalize_selection(source_key.name) in selection or normalize_selection(source_key.identifier()) in selection
            cfg_defaults = cfg.pop("", {})
            for title, title_config in cfg.items():
                title_key = bdmvkey.parse_bdmv_title_key(source_key, title)
                output_config = config.parse_output_config({ **defaults, **cfg_defaults, **title_config }, title_key)
                config_keys = [output_config.name]
                if output_config.season is not None:
                    config_keys.append("%s S%02i" % (output_config.name, output_config.season))
                    if output_config.episode is not None:
                        config_keys.append("%s S%02iE%02i" % (output_config.name, output_config.season, output_config.episode))
                selected_config = any(normalize_selection(key) in selection for key in config_keys)
                if not "all" in selection and not selected_file and not selected_source and not selected_config: continue
                if not force:
                    output_path = get_config_output_path(output_config)
                    if os.path.isfile(output_path):
                        logging.debug("%s is already present", get_config_display_name(output_config))
                        continue
                outputs.append(output_config)
if not outputs:
    logging.warning("Did not find any %s matching the selection", "config" if force else "unexported config")
else:
    logging.info("Identified %i titles to export: %s", len(outputs), ", ".join([get_config_display_name(output) for output in outputs]))

required_images = set[str]()
required_image_names = set[str]()
for output_config in outputs:
    all_config_source_images = get_all_config_source_bdmvs(output_config)
    required_images.update([source.identifier() for source in all_config_source_images])
    required_image_names.update([source.name for source in all_config_source_images])
logging.debug("Identified %i required images", len(required_images))

potential_images = list[str]()
for path, directories, files in os.walk(env.source_directory):
    if "BDMV" in directories:
        potential_images.append(path)
        directories.clear()
    else:
        potential_images += [os.path.join(path, file) for file in files]
logging.debug("Identified %i potential images in %s", len(potential_images), env.source_directory)
def potential_image_likelihood(path):
    name = os.path.basename(path)
    if not required_image_names: return SequenceMatcher(None, normalize_selection(name), str(selection)).ratio()
    return max([SequenceMatcher(None, name, image_name).ratio() for image_name in required_image_names])
potential_images.sort(key=potential_image_likelihood, reverse=True)
logging.debug("Sorted potential images by similarity to required image names")

found_images: Mapping[str, bdmvinfo.BdmvInfo] = {}
for path in potential_images:
    name = os.path.basename(path)
    bdmv_keys = bdmvkey.identify_bdmv_path(name, path)
    if any([bdmv_key.identifier() in required_images for bdmv_key in bdmv_keys]):
        logging.info("Scanning %s", path if verbose else name)
        bdmv = bdmvinfo.BdmvInfo(name=name, path=path, titles={})
        if os.path.exists(os.path.join(path, "BDMV")) or name.endswith(".iso"):
            makemkv_info = command.exec_makemkv(["info", "file:" + path], env, verbose)
            bdmv = bdmvinfo.parse_bdmv_info(name, path, makemkv_info)
        for bdmv_key in bdmv_keys: found_images[bdmv_key.identifier()] = bdmv
        for output_config in outputs[:]:
            output_requirements = set([key.identifier() for key in get_all_config_source_bdmvs(output_config)])
            if not output_requirements <= found_images.keys(): continue
            process_config(output_config, found_images)
            outputs.remove(output_config)
        if not outputs: break

missing_images = set[bdmvkey.BdmvKey]()
for output_config in outputs:
    output_sources = get_all_config_source_bdmvs(output_config)
    missing_images.update([source for source in output_sources if source.identifier() not in found_images])
if missing_images:
    logging.info("Did not find %s", ", ".join([image.name for image in missing_images]))
