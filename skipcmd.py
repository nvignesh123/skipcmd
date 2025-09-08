#!/usr/bin/env python3

import argparse
import logging
import os
import shlex
import subprocess as sp
import sys
import signal
import importlib.util
import pickle
import hashlib
import glob

from concurrent.futures import ThreadPoolExecutor, as_completed

cfg = {
    "time": [],
    "hash": [],
    "settings": {},
}

proclist = []
INCLUDE_LIST = []

def warning(msg):
    logging.warning(msg)

def error(msg):
    logging.error(msg)

def info(msg):
    logging.info(msg)

def debug(msg):
    logging.debug(msg)

def fatal(msg):
    logging.fatal(msg)

class CountingHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.error_count = 0
        self.warning_count = 0

    def emit(self, record):
        if record.levelno == logging.ERROR:
            self.error_count += 1
        elif record.levelno == logging.WARNING:
            self.warning_count += 1

class Error_exit_handler(logging.Handler):
    def emit(self, record):
        if record.levelno >= logging.FATAL:
            sys.exit(1)

def include(file_path):
    INCLUDE_LIST.append(file_path)
    debug(INCLUDE_LIST)
    file_path = os.path.expandvars(file_path)
    spec = importlib.util.spec_from_file_location("config", file_path)
    print(f"Included File => {file_path}")
    config = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(config)
    return config

# TODO - Add find based for non fd installed systems - but will be slower
def fd(search_pattern, directory, opts=""):
    directory = os.path.expandvars(directory)
    cmd = ["fd", search_pattern, directory] + opts.split()

    try:
        result = sp.run(cmd, capture_output=True, text=True, check=True)
        files = result.stdout.splitlines()
        debug(files)
        return files
    except sp.CalledProcessError as e:
        error(f"Failed fd command => {e}")
        return []

def execute(cmd):
    info(f"Running Command => {cmd}")
    proc = sp.Popen(cmd, shell=True, stdout=sp.PIPE, stderr=sp.STDOUT, bufsize=1, text=True)
    proclist.append(proc)
    try:
        for line in iter(proc.stdout.readline, ''):
            print(line.strip())
    except KeyboardInterrupt:
        info("KeyboardInterrupt received, terminating subprocess...")
        proc.terminate()
        proc.wait()
    finally:
        proc.stdout.close()
        return proc.wait()

def handle_signal(signum, frame):
    info(f"Received Signal '{signum}', terminating subprocesses...")
    for proc in proclist:
        proc.terminate()
    sys.exit(0)

def expand_glob_patterns(patterns):
    debug(f"Patterns List => {patterns}")
    expanded_files = []
    for pattern in patterns:
        debug(f"Pattern => {pattern}")
        expanded_files.extend(glob.glob(os.path.expandvars(pattern)))
    debug(f"Expanded Files => {expanded_files}")
    return expanded_files

def calculate_timestamp(file_path):
    expanded_path = os.path.expandvars(file_path)
    if os.path.exists(expanded_path):
        return file_path, os.path.getmtime(expanded_path)
    else:
        warning(f"File not found: {expanded_path}")
        return file_path, None

def calculate_hash(file_path):
    expanded_path = os.path.expandvars(file_path)
    if os.path.exists(expanded_path):
        with open(expanded_path, 'rb') as f:
            file_hash = hashlib.sha256(f.read()).hexdigest()
            return file_path, file_hash
    else:
        warning(f"File not found: {expanded_path}")
        return file_path, None

def calculate_timestamps(file_list):
    timestamps = {}
    with ThreadPoolExecutor() as executor:
        future_to_file = {executor.submit(calculate_timestamp, file_path): file_path for file_path in file_list}
        for future in as_completed(future_to_file):
            file_path, timestamp = future.result()
            if timestamp is not None:
                timestamps[file_path] = timestamp
    return timestamps

def calculate_hashes(file_list):
    hashes = {}
    with ThreadPoolExecutor() as executor:
        future_to_file = {executor.submit(calculate_hash, file_path): file_path for file_path in file_list}
        for future in as_completed(future_to_file):
            file_path, file_hash = future.result()
            if file_hash is not None:
                hashes[file_path] = file_hash
    return hashes

def load_status_from_pkl(pkl_file):
    if os.path.exists(pkl_file):
        with open(pkl_file, 'rb') as f:
            return pickle.load(f)
    return {'timestamps': {}, 'hashes': {}, 'last_status': None, 'last_command': None}

def save_status_to_pkl(timestamps, hashes, status, command, pkl_file):
    with open(pkl_file, 'wb') as f:
        pickle.dump({'timestamps': timestamps, 'hashes': hashes, 'last_status': status, 'last_command': command}, f)
    info(f"Status saved to {pkl_file}")

def diff(current, previous, label):
    differences = {k: current[k] for k in current if k not in previous or current[k] != previous[k]}
    if differences:
        info(f"Differences in {label}:")
        for k, v in differences.items():
            info(f"{k}: {v}")

def main():
    parser = argparse.ArgumentParser(description="Wrapper script to skip a cmd based on inputs")
    parser.add_argument('command', nargs=argparse.REMAINDER, help='Command to be executed')
    parser.add_argument('-d', dest="debug", required=False, action="store_true", help='Debug prints')
    parser.add_argument('-task', dest="task", required=False, default=None, help='Task name')
    parser.add_argument('-cfg', dest="cfg", required=False, default=None, help='Config file path')
    args = parser.parse_args()

    if args.debug:
        logging.basicConfig(format='[%(asctime)s][%(levelname)s] %(message)s', level=logging.DEBUG)
    else:
        logging.basicConfig(format='[%(asctime)s][%(levelname)s] %(message)s', level=logging.INFO)

    counting_handler = CountingHandler()
    error_exit_handler = Error_exit_handler()
    logger = logging.getLogger()
    logger.addHandler(error_exit_handler)
    logger.addHandler(counting_handler)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)
    
    config_dir = os.path.join(os.environ.get("PROJECT_ROOT"),"cfg","skipcmd")
    output_dir = os.path.join(os.environ.get("PROJECT_ROOT"),"output","skipcmd")
    
    os.makedirs(output_dir,exist_ok=True)

    if args.task:
        if os.path.exists(os.path.join(config_dir,f"{args.task}.py")):
            config = include(os.path.join(config_dir,f"{args.task}.py"))
            pkl_file = os.path.join(output_dir,f"{args.task}.pkl")
        else:
            fatal(f"Provided -task not found in dir => {config_dir}")
    elif args.cfg:
        config = include(args.cfg)
        config_basename = os.path.basename(args.cfg)
        pkl_file = os.path.join(output_dir,f"{config_basename.rstrip('.py')}.pkl")
    else:
        fatal("Neither -cfg or -task not provided")

    config.cfg["time"] = expand_glob_patterns(config.cfg["time"])
    config.cfg["hash"] = expand_glob_patterns(config.cfg["hash"])

    current_timestamps = calculate_timestamps(config.cfg["time"])
    current_hashes = calculate_hashes(config.cfg["hash"])

    previous_status = load_status_from_pkl(pkl_file)
    previous_timestamps = previous_status.get('timestamps', {})
    previous_hashes = previous_status.get('hashes', {})
    last_status = previous_status.get('last_status', None)
    last_command = previous_status.get('last_command', None)

    command_str = ' '.join(args.command)

    if (
        current_timestamps != previous_timestamps or
        current_hashes != previous_hashes or
        command_str != last_command or
        last_status != 0):
        info("Changes detected or last run failed. Executing command.")
        if not args.command:
            error("No command provided to execute.")
            sys.exit(1)

        if previous_timestamps or previous_hashes:
            diff(current_timestamps, previous_timestamps, "timestamps")
            diff(current_hashes, previous_hashes, "hashes")

        command_list = shlex.split(command_str)
        
        status = execute({' '.join(shlex.quote(arg) for arg in command_list)})
        save_status_to_pkl(current_timestamps, current_hashes, status, command_str, pkl_file)
    else:
        info("No changes in timestamps, hashes, or command and last run was successful. Skipping command execution.")
    info(f"ERRORS => {counting_handler.error_count} ; WARNINGS => {counting_handler.warning_count}")

if __name__ == "__main__":
    main()