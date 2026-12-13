#      _/_/_/_/ _/_/    _/            _/        _/       _/_/_/
#     _/         _/         _/_/_/   _/_/_/  _/_/_/_/ _/         _/_/_/ _/_/_/_/   _/_/   _/  _/_/
#    _/_/_/     _/    _/   _/    _/ _/    _/  _/     _/  _/_/ _/    _/     _/   _/_/_/_/ _/_/
#   _/         _/    _/   _/    _/ _/    _/  _/     _/    _/ _/    _/   _/     _/       _/
#  _/         _/_/    _/   _/_/_/ _/    _/    _/_/   _/_/_/   _/_/_/ _/_/_/_/   _/_/_/ _/
#                             _/                               by: WeegeeNumbuh1
#                        _/_/

"""
A comprehensive flight-tracking and logging program that renders live ADS-B info of nearby aircraft to an RGB-Matrix display.
Heavily inspired by https://github.com/ColinWaddell/its-a-plane-python.
Uses the FlightAware API for info outside what ADS-B can provide.
"""
"""
    Copyright (C) 2026, WeegeeNumbuh1.

    This program is free software: you can redistribute it and/or modify
    it under the terms of the GNU General Public License as published by
    the Free Software Foundation, either version 3 of the License, or
    (at your option) any later version.

    This program is distributed in the hope that it will be useful,
    but WITHOUT ANY WARRANTY; without even the implied warranty of
    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
    GNU General Public License for more details.

    You should have received a copy of the GNU General Public License
    along with this program. If not, see <https://www.gnu.org/licenses/>.
"""
"""
Author's comments:

**This code is cooked**
Pray your IDE can help you, ye who enter here.
"""
# =============== Imports ==================
# ==========================================
import time
START_TIME: float = time.monotonic()
import datetime
STARTED_DATE: datetime = datetime.datetime.now()
VERSION: str = 'v.11.10.3 --- 2026-12-12'
import os
import argparse
import sys
import math
from pathlib import Path
import json
import signal
import threading
import asyncio
from collections import deque
from functools import lru_cache
from string import Formatter
import random
from getpass import getuser
import socket
import logging
import unicodedata
import traceback
import faulthandler
from io import BufferedWriter
import concurrent.futures as CF

if __name__ != '__main__':
    print("FlightGazer cannot be imported as a module.")
    sys.exit(1)

CURRENT_EXE = sys.executable
if 'FlightGazer-pyvenv' in CURRENT_EXE:
    INSTALLED = True
else:
    INSTALLED = False

argflags = argparse.ArgumentParser(
    description = (
        f"FlightGazer ({VERSION}), a comprehensive flight-tracking and logging program that "
        "renders live ADS-B info of nearby aircraft to an RGB-Matrix display.\n"
        "Copyright (C) 2026, WeegeeNumbuh1.\n"
        "This program comes with ABSOLUTELY NO WARRANTY; for details see the GNU GPL v3."),
    epilog = ("Protip: Ensure your location is set in your dump1090 configuration!\n"
            "Report bugs to WeegeeNumbuh1: <https://github.com/WeegeeNumbuh1/FlightGazer>")
    )
argflags.add_argument(
    '-i', '--interactive',
    action='store_true',
    help="Print live data to console. If this flag is not used, only log output is sent to stdout."
)
argflags.add_argument(
    '-e', '--emulate',
    action='store_true',
    help="Run the display in emulator mode via RGBMatrixEmulator."
)
argflags.add_argument(
    '-d', '--nodisplay',
    action='store_true',
    help="Only show console output and do not use the display. Implies Interactive mode."
)
argflags.add_argument(
    '-f', '--nofilter',
    action='store_true',
    help=("Disable filtering and show all aircraft detected by dump1090.\n"
    "Disables API fetching and Display remains as a clock.\n"
    "Implies Interactive mode.")
)
argflags.add_argument(
    '-v', '--verbose',
    action='store_true',
    help=("Log/display more detailed messages.\n"
    "This flag is useful for debugging.")
)
args = argflags.parse_args()
if args.interactive:
    INTERACTIVE: bool = True
else:
    INTERACTIVE = False
if args.emulate:
    EMULATE_DISPLAY: bool = True
else:
    EMULATE_DISPLAY = False
if args.nodisplay:
    NODISPLAY_MODE: bool = True
    INTERACTIVE = True
else:
    NODISPLAY_MODE = False
if args.nofilter:
    NOFILTER_MODE: bool = True
    INTERACTIVE = True
else:
    NOFILTER_MODE = False
if args.verbose:
    VERBOSE_MODE: bool = True
else:
    VERBOSE_MODE = False

FORGOT_TO_SET_INTERACTIVE: bool = False
if os.environ.get('TMUX') is not None or 'tmux' in os.environ.get('TERM', ''):
    INSIDE_TMUX: bool = True
else:
    INSIDE_TMUX = False
SYSTEMD_NOTIFY_SOCKET = os.environ.get('NOTIFY_SOCKET')
if (SYSTEMD_WATCHDOG_SEC := os.environ.get('WATCHDOG_USEC')):
    SYSTEMD_WATCHDOG_SEC = int(SYSTEMD_WATCHDOG_SEC) / 2000000
THIS_PID = os.getpid()

# =========== Initialization I =============
# ==========================================

def systemd_notify(message: str) -> None:
    """ Send a notification to systemd via `NOTIFY_SOCKET`.
    Uses the global `SYSTEMD_NOTIFY_SOCKET` for the actual socket.
    Safe to use even if this script isn't using systemd or the notify type.
    ### Sources:
    - https://oneuptime.com/blog/post/2026-03-02-how-to-use-systemd-type-notify-for-ready-signaling-on-ubuntu/view
    - https://man7.org/linux/man-pages/man3/sd_notify.3.html
    """
    notify_socket = SYSTEMD_NOTIFY_SOCKET
    if not notify_socket:
        return

    if notify_socket.startswith('@'):
        notify_socket = '\0' + notify_socket[1:]

    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_CLOEXEC) as sock:
        sock.sendto(message.encode(), notify_socket)

systemd_notify(f'MAINPID={THIS_PID}')

EXIT_EVENT = threading.Event()
""" Another exit signal (actually important) """

# setup logging
main_logger = logging.getLogger("FlightGazer")
CURRENT_DIR = Path(__file__).resolve().parent
is_posix: bool = False
if os.name == 'posix':
    is_posix = True
    try:
        PATH_OWNER = CURRENT_DIR.owner()
        OWNER_HOME = os.path.expanduser(f"~{PATH_OWNER}")
    except Exception:
        PATH_OWNER = None
        OWNER_HOME = Path.home()
else:
    is_posix = False
    PATH_OWNER = None
    OWNER_HOME = Path.home()

try:
    CURRENT_USER = getuser()
except OSError:
    CURRENT_USER = "< Unknown >"
LOGFILE = Path(CURRENT_DIR, "FlightGazer-log.log")
EVENTLOG = Path(CURRENT_DIR, "FlightGazer-events.log")
try: # should basically work all the time since we're running as root, but this costs nothing
    LOGFILE.touch(mode=0o777, exist_ok=True)
    with open(LOGFILE, 'a') as f:
        f.write("\n") # append a newline at the start of logging
    del f
except PermissionError:
    import tempfile
    workingtempdir = tempfile.gettempdir()
    LOGFILE = Path(workingtempdir, "FlightGazer-log.log")
    LOGFILE.touch(mode=0o777, exist_ok=True)
    with open(LOGFILE, 'a') as f:
        f.write("\n")
    del f

logging_format = logging.Formatter(
    fmt='%(asctime)s.%(msecs)03d - %(threadName)s | %(levelname)s: %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    )
logging_format2 = logging.Formatter(
    fmt='%(asctime)s.%(msecs)03d | %(levelname)s: %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    )

# set root logger to write out to file but not stdout
logging.basicConfig(
    filename=LOGFILE,
    format='%(asctime)s.%(msecs)03d - %(name)s %(threadName)s | %(levelname)s: %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    encoding='utf-8',
    level=logging.DEBUG if VERBOSE_MODE else logging.INFO,
)

# add a stdout stream for the logger that we can disable if we run interactively
# NB: in `main_logger.handlers` this handler will be in index 0 (the default one we set above does not add a handler),
# so to stop the stdout stream, use main_logger.removeHandler()
stdout_stream = logging.StreamHandler(sys.stdout)
stdout_stream.setLevel(logging.NOTSET)
stdout_stream.setFormatter(logging_format)
main_logger.addHandler(stdout_stream)
# also add in the event logs
event_logger = logging.getLogger("FlightGazer-Events")
if not VERBOSE_MODE:
    event_logger.propagate = False
event_stream = logging.FileHandler(EVENTLOG)
event_stream.setLevel(logging.NOTSET)
event_stream.setFormatter(logging_format2)
event_logger.addHandler(event_stream)

# When logging level is set to DEBUG, the requests library will spam the log for each time dump1090 is polled.
# While verbosity is nice, this is excessive, so we bump up the logging level
logging.getLogger("urllib3.connectionpool").setLevel(logging.INFO)

def write_bad_state_semaphore(write_the_file: bool, bypass: bool = False) -> None:
    """ If FlightGazer ends up in a degraded state, send a signal for external apps.
    This only works if `state_file` is not None (but can be overridden if `bypass` is `True`).
    Pass `True` in the first argument to write the file, `False` to delete it.
    It's safe to pass `False` even if the file doesn't exist. """
    if not bypass and not state_json:
        return
    try:
        if write_the_file:
            BAD_SEMAPHORE_FILE.touch(exist_ok=True)
        else:
            BAD_SEMAPHORE_FILE.unlink(missing_ok=True)
    except Exception:
        pass

unexpected_oops: int = 0
""" Amount of errors we didn't expect (tracked to prevent log spamming) """
oops_cutoff: int = 50
""" How many times we can spam the log for exceptions """
def catcher(exctype, value, tb):
    """ Catch uncaught exceptions and dump to log.
    https://stackoverflow.com/a/73119119 """
    global unexpected_oops
    unexpected_oops += 1
    if unexpected_oops < oops_cutoff:
        main_logger.exception(''.join(traceback.format_exception(exctype, value, tb)))
    elif unexpected_oops == oops_cutoff:
        main_logger.exception(''.join(traceback.format_exception(exctype, value, tb)))
        main_logger.error(f"Unhandled error count has reached {oops_cutoff}, suppressing further errors to prevent log spam.")
        main_logger.error("Please report this problem to the developer.")
        # there really shouldn't be this many unhandled errors
        write_bad_state_semaphore(True)

sys.excepthook = catcher
main_logger.info("==============================================================")
main_logger.info("===                 Welcome to FlightGazer!                ===")
main_logger.info("==============================================================")
main_logger.info(f"FlightGazer Version: {VERSION}")
main_logger.info(f"Script started: {STARTED_DATE}")
if PATH_OWNER:
    main_logger.info(f"We are running in \'{CURRENT_DIR}\' (owned by \'{PATH_OWNER}\')")
else:
    main_logger.info(f"We are running in \'{CURRENT_DIR}\'")
main_logger.info(f"Using: \'{CURRENT_EXE}\' as \'{CURRENT_USER}\' with PID: {THIS_PID}")
main_logger.debug(">>> Verbose mode enabled. <<<")
main_logger.debug(f"Python version: {sys.version}")
main_logger.debug(f"Text output buffering at startup: {isinstance(sys.__stdout__.buffer, BufferedWriter)}")
if LOGFILE != Path(CURRENT_DIR, "FlightGazer-log.log"):
    main_logger.error(f"***** Could not write log file! Using temp directory: {LOGFILE} *****")
main_logger.info(f"Running inside tmux?: {INSIDE_TMUX}")
if SYSTEMD_NOTIFY_SOCKET:
    main_logger.debug(f"Running with systemd: notify socket at {SYSTEMD_NOTIFY_SOCKET} "
                      f"and with a watchdog of {SYSTEMD_WATCHDOG_SEC} seconds")
    systemd_notify(f'STATUS=Main script started.')
main_logger.info("Running integrity checks...")

BAD_SEMAPHORE_FILE = Path("/run/FlightGazer/not_good")
STATE_FILE = Path("/run/FlightGazer/current_state.json")
FAULTDUMP = Path("/run/FlightGazer/dumpy")
# check if the last shutdown was caused by an error
if BAD_SEMAPHORE_FILE.exists():
    main_logger.error("FlightGazer's last shutdown was caused by a "
                      "critical error or was running in a degraded state and not shut down properly.")
    main_logger.error("If this error keeps appearing in the log, please report this problem to the developer.")
    write_bad_state_semaphore(False, bypass=True)
if STATE_FILE.is_file() and STATE_FILE.stat().st_size > 0:
    main_logger.error("FlightGazer may have crashed unexpectedly at last runtime, was killed by the system, or not shut down properly.")
    main_logger.error("If this error keeps appearing in the log, please report this problem to the developer.")
    STATE_FILE.unlink()
if FAULTDUMP.is_file() and FAULTDUMP.stat().st_size > 0:
    main_logger.info("FlightGazer managed to save a traceback of its previous crash.")
    main_logger.info(f"The first 200 lines have been copied to the logfile at {LOGFILE}.")
    with open(FAULTDUMP, 'r', encoding='utf-8') as df:
        with open(LOGFILE, 'a') as lf:
            lf.write("***** BEGIN FLIGHTGAZER CRASH DUMP *****\n")
            for i, df_ in enumerate(df):
                if i >= 199:
                    break
                lf.write(df_)
            if i >= 199:
                lf.write("\n...the output of this crash has been truncated.\n")
            lf.write("\n***** END OF CRASH DUMP *****\n")
    del df, df_, lf, i
    FAULTDUMP.unlink()
if EVENTLOG.exists() and EVENTLOG.stat().st_size == 0:
    main_logger.info(f"Created new events log at \'{EVENTLOG}\'")
    event_logger.info("Welcome to the beginning of the FlightGazer events log!")
if VERBOSE_MODE:
    # functionality like < v.11.6.0
    main_logger.info("Notice: The event logger will have its logs included in this log as VERBOSE_MODE is set.")

def preinit_handler(signum, frame):
    """ Meant for handling exit signals before the main loop starts """
    main_logger.critical("Caught Ctrl+C, exiting...")
    EXIT_EVENT.set()
    systemd_notify(f'STATUS=Startup canceled.')
    raise KeyboardInterrupt

main_logger.debug("Loading modules...")
# external imports
try:
    import requests
    from pydispatch import dispatcher # pip install pydispatcher *not* pip install pydispatch
    import schedule
    import psutil
    from suntime import Sun, SunTimeException
    try:
        # faster json deserialization for the dump1090 processing loop
        # Fun stats from testing:
        # - orjson is 2-3x faster than the built-in json module
        # - orjson is 1.05-1.2x faster than msgspec (even after reusing a decoder, as suggested in the msgspec docs)
        import orjson
        ORJSON_IMPORTED = True
    except ImportError:
        ORJSON_IMPORTED = False # we can always fall back on the standard json library
    main_logger.debug("External modules load-in successful.")
except Exception as e:
    main_logger.exception(f"{e}")
    main_logger.critical("Could not load required 3rd-party modules.")
    if INSTALLED:
        main_logger.critical("The virtual environment must be rebuilt. "
                             "Run the initialization script or restart the service.")
        write_bad_state_semaphore(True, bypass=True)
    sys.exit(1)
# our utilities
try:
    from utilities.flags import getICAO
    from utilities.registrations import registration_from_hexid as reg_lookup
    from utilities.animator import Animator
    from utilities import operators as op
    main_logger.debug("Internal modules load-in successful.")
except Exception as e:
    main_logger.exception(f"{e}")
    main_logger.critical("Could not load or find required internal modules.")
    main_logger.critical("FlightGazer needs to be reinstalled.")
    if INSTALLED:
        write_bad_state_semaphore(True, bypass=True)
    sys.exit(1)

# Main "constants"
CONFIG_FILE = Path(CURRENT_DIR, "config.yaml")
FLYBY_STATS_FILE = Path(CURRENT_DIR, "flybys.csv")
DATABASE_FILE = Path(CURRENT_DIR, "utilities", "database.db")
API_URL: str = "https://aeroapi.flightaware.com/aeroapi/"
API_CACHE_DATABASE = Path(CURRENT_DIR, "API_cache.db")
USER_AGENT: dict = {'User-Agent': "Wget/1.25.0"}
""" Use Wget user-agent for our requests """
LOOP_INTERVAL: float = 2
""" in seconds. Affects how often we poll `dump1090`'s json (which itself atomically updates every second).
Affects how often other processing threads handle data as they are triggered on every update. """
RGB_COLS: int = 64
RGB_ROWS: int = 32
API_COST_PER_CALL: float = 0.005
""" How much it costs to do a single API call (may change in the future).
Current as of `VERSION` """
BEYOND_LOS_LIMIT = 290
""" Criteria for determining if a plane is detected beyond typical LOS limits for ADS-B, in nautical miles. """

# load in all the display-related modules
EMULATOR_CONFIG = Path(CURRENT_DIR, 'emulator_config.json')
DISPLAY_IS_VALID: bool = True
if not NODISPLAY_MODE:
    main_logger.debug("Loading display drivers...")
    try:
        if not EMULATE_DISPLAY:
            try:
                from rgbmatrix import graphics
                from rgbmatrix import RGBMatrix, RGBMatrixOptions
                main_logger.debug("rgbmatrix successfully loaded")
            except ImportError:
                # check if the rgbmatrix library is in the user home directory
                # In some environments, the system-wide bindings don't work
                if (RGBMATRIX_DIR := Path(OWNER_HOME, "rpi-rgb-led-matrix")).exists():
                    sys.path.append(Path(RGBMATRIX_DIR, 'bindings', 'python'))
                    try:
                        from rgbmatrix import graphics
                        from rgbmatrix import RGBMatrix, RGBMatrixOptions
                        if VERBOSE_MODE:
                            main_logger.warning("rgbmatrix software framework was found, but does not appear to be installed.")
                            main_logger.info(">>> Please check your rgbmatrix install and correct this issue.")
                        else:
                            main_logger.info(f"Using rgbmatrix library found at \'{RGBMATRIX_DIR}\' (was it installed correctly?)")
                    except ImportError:
                        main_logger.warning("rgbmatrix software framework not found. Switching to display emulation mode.")
                        EMULATE_DISPLAY = True
                else:
                    main_logger.warning("rgbmatrix software framework not found. Switching to display emulation mode.")
                    EMULATE_DISPLAY = True

        if EMULATE_DISPLAY:
            import types
            emu_adapter_type = None
            if EMULATOR_CONFIG.is_file():
                emu_ = ''
                with open(EMULATOR_CONFIG, 'r') as f:
                    for line in f:
                        if '"display_adapter":' in line:
                            emu_ = line.strip()
                            break
                if 'browser' in emu_:
                    emu_adapter_type = 'browser'
                elif 'raw' in emu_:
                    emu_adapter_type = 'raw'
                else:
                    emu_adapter_type = 'other'
                del emu_, f, line
            try:
                # monkey patch this so it loads the config file from our running directory
                os.environ['RGBME_SUPPRESS_ADAPTER_LOAD_ERRORS'] = "True"
                from RGBMatrixEmulator.emulation.options import RGBMatrixEmulatorConfig
                RGBMatrixEmulatorConfig.CONFIG_PATH = EMULATOR_CONFIG
                if emu_adapter_type:
                    match emu_adapter_type:
                        case 'browser':
                            main_logger.info("Emulator will be loaded using the browser adapter.")
                        case 'raw':
                            main_logger.warning("Emulator will be loaded with the raw display adapter. This is untested.")
                        case _:
                            main_logger.warning("Emulator will be loaded using a different adapter type. This is not supported!")
                from RGBMatrixEmulator import graphics
                # the below line monkey patches imports to use the emulator even if rgbmatrix is installed
                sys.modules['rgbmatrix'] = types.SimpleNamespace(graphics=graphics)
                from RGBMatrixEmulator import RGBMatrix, RGBMatrixOptions
                # handle case when a really, really slow client can't handle the emulator in the browser
                # and it sets off a wave of WebSocketClosedError spam in the log
                logging.getLogger("tornado").setLevel(logging.CRITICAL)
                logging.getLogger("tornado.access").setLevel(logging.WARNING) # suppress some of the access logging details
                logging.getLogger("PIL.Image").setLevel(logging.INFO)
                main_logger.debug("RGBMatrixEmulator successfully imported.")
            except ImportError:
                DISPLAY_IS_VALID = False
                main_logger.error("Display module \'RGBMatrixEmulator\' not found "
                                  "or failed to load. There will be no display output!")
                main_logger.warning(">>> Please check the working environment, "
                                    "reboot the system, and do a reinstallation if necessary.")
                main_logger.warning("    If this error continues to occur, submit a bug report to the developer.")
                main_logger.warning(">>> This script will still function as a basic flight parser and stat generator,")
                main_logger.warning("    if the environment allows.")
                main_logger.warning(">>> If you're sure you don't want to use any display output,")
                main_logger.warning("    use the \'-d\' flag to suppress this warning.")
                if INSTALLED:
                    write_bad_state_semaphore(True, bypass=True)
                time.sleep(2)

        # these modules depend on the above, so they should load successfully at this point,
        # but if they break somehow, we can still catch it
        from setup import colors, fonts

    # Catch case when rgbmatrix is present but we're forced to use emulation mode and RGBMatrixEmulator doesn't load
    # (thus the submodules also fail to load)
    except NotImplementedError:
        DISPLAY_IS_VALID = False
        main_logger.debug("Display submodules could not be loaded when using Emulate Mode")

    # Most likely case at this point would be the font files missing
    except Exception as e:
        DISPLAY_IS_VALID = False
        main_logger.error("Display modules failed to load. There will be no display output!")
        main_logger.exception(f"Error details regarding \'{e}\':")
        main_logger.warning(">>> Please check the working environment, "
                            "reboot the system, and do a reinstallation if necessary.")
        main_logger.warning("    If this error continues to occur, submit a bug report to the developer.")
        main_logger.warning(">>> This script will still function as a basic flight parser and stat generator")
        main_logger.warning("    if the environment allows.")
        main_logger.warning(">>> If you're sure you don't want to use any display output,")
        main_logger.warning("    use the \'-d\' flag to suppress this warning.")
        if INSTALLED:
            write_bad_state_semaphore(True, bypass=True)
        time.sleep(2)
else:
    DISPLAY_IS_VALID = False
    main_logger.info("Display output disabled. Running in console-only mode.")
main_logger.debug(f"Bootstrap time: {((time.monotonic() - START_TIME) * 1000):.3f} ms")
main_logger.info("Integrity check complete.")

# If we invoked this script by terminal and we forgot to set any flags, set this flag.
# This affects how to handle our exit signals (previously)
if not INTERACTIVE and sys.__stdin__.isatty():
    FORGOT_TO_SET_INTERACTIVE = True

# if VERBOSE_MODE:
#     connected_loggers = []
#     for key in logging.Logger.manager.loggerDict:
#         connected_loggers.append(key)
#     main_logger.debug(f"Connected loggers: {", ".join(connected_loggers)}")

# make additional use for psutil
this_process = psutil.Process()
CORE_COUNT = os.cpu_count()
if CORE_COUNT is None: CORE_COUNT = 1
if psutil.LINUX:
    main_logger.debug(f"FlightGazer has been assigned to CPU {this_process.cpu_num()}")

# make the scheduling thread more resilient
class SafeScheduler(schedule.Scheduler):
    """
    An implementation of `Scheduler` that catches jobs that fail, logs their
    exception tracebacks as errors, optionally reschedules the jobs for their
    next run time, and keeps going.

    Use this to run jobs that may or may not crash without worrying about
    whether other jobs will run or if they'll crash the entire script.
    ### Source:
    https://gist.github.com/mplewis/8483f1c24f2d6259aef6?permalink_comment_id=3703372#gistcomment-3703372
    """

    def __init__(
            self,
            reschedule_on_failure=True,
            minutes_after_failure=0,
            seconds_after_failure=0
        ):
        """
        If `reschedule_on_failure` is True, jobs will be rescheduled for their
        next run as if they had completed successfully. If False, they'll run
        on the next run_pending() tick.
        """
        self.reschedule_on_failure = reschedule_on_failure
        self.minutes_after_failure = minutes_after_failure
        self.seconds_after_failure = seconds_after_failure
        super().__init__()

    def _run_job(self, job):
        global unexpected_oops
        try:
            super()._run_job(job)
        except Exception as e:
            unexpected_oops += 1
            if unexpected_oops < oops_cutoff:
                main_logger.exception(f"A job ran into this error: {e}")
            elif unexpected_oops == oops_cutoff:
                main_logger.exception(f"A job ran into this error: {e}")
                main_logger.error(f"Error count has reached {oops_cutoff}, suppressing further errors to prevent log spam.")
                main_logger.error("Please report this problem to the developer.")
            if self.reschedule_on_failure:
                if self.minutes_after_failure != 0 or self.seconds_after_failure != 0:
                    main_logger.debug(
                        f"Rescheduled in {self.minutes_after_failure} minutes "
                        f"and {self.seconds_after_failure} seconds."
                    )
                    job.last_run = None
                    job.next_run = (
                        datetime.datetime.now()
                        + datetime.timedelta(
                            minutes=self.minutes_after_failure,
                            seconds=self.seconds_after_failure
                        )
                    )
                else:
                    main_logger.debug("Rescheduled failed job.")
                    job.last_run = datetime.datetime.now()
                    job._schedule_next_run()
            else:
                main_logger.debug("Job canceled.")
                self.cancel_job(job)
main_scheduler = SafeScheduler()

# =========== Settings Load-in =============
# ==========================================

# Define our settings and initialize to defaults
FLYBY_STATS_ENABLED: bool = True
HEIGHT_LIMIT: int|float = 15000
RANGE: int|float = 2
API_KEY: str|None = ""
API_DAILY_LIMIT: int|None = None
CLOCK_24HR: bool = True
CUSTOM_DUMP1090_LOCATION: str = ""
CUSTOM_DUMP978_LOCATION: str = ""
BRIGHTNESS: int = 100
GPIO_SLOWDOWN: int = 2
HAT_PWM_ENABLED: bool = False
LED_PWM_BITS: int = 8
UNITS: int = 0
FLYBY_STALENESS: int = 30
ENHANCED_READOUT: bool = False
ENABLE_TWO_BRIGHTNESS: bool = True
BRIGHTNESS_2: int = 50
BRIGHTNESS_SWITCH_TIME: dict = {"Sunrise": "06:00", "Sunset": "18:00"}
USE_SUNRISE_SUNSET: bool = True
ACTIVE_PLANE_DISPLAY_BRIGHTNESS: int|None = None
LOCATION_TIMEOUT: int = 60
ENHANCED_READOUT_AS_FALLBACK: bool = False
FOLLOW_THIS_AIRCRAFT: str = ""
DISPLAY_SWITCH_PROGRESS_BAR: bool = True
CLOCK_CENTER_ROW: dict = {"ROW1": 1, "ROW2": None}
ALTERNATIVE_FONT: bool = False
API_COST_LIMIT: float|None = None
JOURNEY_PLUS: bool = False
FASTER_REFRESH: bool = False
PREFER_LOCAL: bool = True
WRITE_STATE: bool = True
API_SCHEDULE: dict = {
    'ENABLED': False,
    'SUNDAY': {
        '0-11':  '------xxxxxx',
        '12-23': 'xxxxxxxxxxx-',
    },
    'MONDAY': {
        '0-11':  '-------xxx--',
        '12-23': '-----xxxxxx-',
    },
    'TUESDAY': {
        '0-11':  '-------xxx--',
        '12-23': '-----xxxxxx-',
    },
    'WEDNESDAY': {
        '0-11':  '-------xxx--',
        '12-23': '-----xxxxxx-',
    },
    'THURSDAY': {
        '0-11':  '-------xxx--',
        '12-23': '-----xxxxxx-',
    },
    'FRIDAY': {
        '0-11':  '-------xxx--',
        '12-23': '-----xxxxxx-',
    },
    'SATURDAY': {
        '0-11':  '------xxxxxx',
        '12-23': 'xxxxxxxxxxx-',
    }
}
SHOW_EVEN_MORE_INFO: bool = True
NO_GROUND_TRACKING: bool = False
CLOCK_CENTER_ROW_CYCLE: bool = False
OPENWEATHER_API_KEY: str = ''
UNITS_WX: int|None = 0
PREFER_ICAO_CODES: bool = False
EXTENDED_DETAILS: bool = False
DISABLE_ACTIVE_BRIGHTNESS_AT_NIGHT: bool = False
SCROLLING_SPEED: int = 30
API_PERSISTENT_CACHE: bool = False
IGNORE_AIRCRAFT_ICAOS: set | str = ''
NO_DUMP978_SEARCH: bool = True
DISPLAY_ROTATE: bool = False
PANEL_COLOR_ORDER: int|None = 0

# Advanced options for LED Matrix setups that don't use the Adafruit Bonnet
ADV_LED_PWM_LSB = 130
ADV_LED_HARDWARE_MAPPING = None # don't provide a default
ADV_LED_ROW_ADDRESS_TYPE = 0
ADV_LED_MULTIPLEXING = 0
ADV_LED_SCAN_MODE = 0
ADV_LED_DISABLE_HARDWARE_PULSING = None # don't provide a default
ADV_LED_INVERSE_COLORS = False
ADV_LED_RGB_SEQUENCE = 'RGB'
ADV_LED_PANEL_TYPE = ''
ADV_LED_LIMIT_REFRESH_RATE = 0
ADV_LED_PIXEL_MAPPER_CONFIG = ''
ADV_LED_LIMIT_REFRESH_RATE = 0
ADV_LED_DISABLE_BUSY_WAITING = False
ADV_LED_PWM_DITHER_BITS = 0

# Programmer's notes for settings that are dicts:
# Don't change key names or extend the dict. You're stuck with them once baked into this script.
# Why? The settings migrator can't handle migrating dicts that have different keys.
# ex: SETTING = {'key1':val1, 'key2':val2} (user's settings)
#     SETTING = {'key1':val10, 'key2':val20, 'key3':val3} (some hypothetical extension for SETTING in new config)
#     * settings migration *
#     SETTING = {'key1':val1, 'key2':val2} (migrated settings)

# Create our settings as a dict
# NB: if we don't want to load certain settings,
#     we can simply remove elements from this dictionary
#     but be cautious of leaving out keys that are used elsewhere
default_settings: dict = {
    "FLYBY_STATS_ENABLED": FLYBY_STATS_ENABLED,
    "HEIGHT_LIMIT": HEIGHT_LIMIT,
    "RANGE": RANGE,
    "API_KEY": API_KEY,
    "API_DAILY_LIMIT": API_DAILY_LIMIT,
    "CLOCK_24HR": CLOCK_24HR,
    "CUSTOM_DUMP1090_LOCATION": CUSTOM_DUMP1090_LOCATION,
    "CUSTOM_DUMP978_LOCATION": CUSTOM_DUMP978_LOCATION,
    "BRIGHTNESS": BRIGHTNESS,
    "GPIO_SLOWDOWN": GPIO_SLOWDOWN,
    "HAT_PWM_ENABLED": HAT_PWM_ENABLED,
    "LED_PWM_BITS": LED_PWM_BITS,
    "UNITS": UNITS,
    "FLYBY_STALENESS": FLYBY_STALENESS,
    "ENHANCED_READOUT": ENHANCED_READOUT,
    "ENABLE_TWO_BRIGHTNESS": ENABLE_TWO_BRIGHTNESS,
    "BRIGHTNESS_2": BRIGHTNESS_2,
    "BRIGHTNESS_SWITCH_TIME": BRIGHTNESS_SWITCH_TIME,
    "USE_SUNRISE_SUNSET": USE_SUNRISE_SUNSET,
    "ACTIVE_PLANE_DISPLAY_BRIGHTNESS": ACTIVE_PLANE_DISPLAY_BRIGHTNESS,
    "LOCATION_TIMEOUT": LOCATION_TIMEOUT,
    "ENHANCED_READOUT_AS_FALLBACK": ENHANCED_READOUT_AS_FALLBACK,
    "FOLLOW_THIS_AIRCRAFT": FOLLOW_THIS_AIRCRAFT,
    "DISPLAY_SWITCH_PROGRESS_BAR": DISPLAY_SWITCH_PROGRESS_BAR,
    "CLOCK_CENTER_ROW": CLOCK_CENTER_ROW,
    "ALTERNATIVE_FONT": ALTERNATIVE_FONT,
    "API_COST_LIMIT": API_COST_LIMIT,
    "JOURNEY_PLUS": JOURNEY_PLUS,
    "FASTER_REFRESH": FASTER_REFRESH,
    "PREFER_LOCAL": PREFER_LOCAL,
    "WRITE_STATE": WRITE_STATE,
    "API_SCHEDULE": API_SCHEDULE,
    "SHOW_EVEN_MORE_INFO": SHOW_EVEN_MORE_INFO,
    "NO_GROUND_TRACKING": NO_GROUND_TRACKING,
    "CLOCK_CENTER_ROW_CYCLE": CLOCK_CENTER_ROW_CYCLE,
    "OPENWEATHER_API_KEY": OPENWEATHER_API_KEY,
    "UNITS_WX": UNITS_WX,
    "PREFER_ICAO_CODES": PREFER_ICAO_CODES,
    "EXTENDED_DETAILS": EXTENDED_DETAILS,
    "DISABLE_ACTIVE_BRIGHTNESS_AT_NIGHT": DISABLE_ACTIVE_BRIGHTNESS_AT_NIGHT,
    "SCROLLING_SPEED": SCROLLING_SPEED,
    "API_PERSISTENT_CACHE": API_PERSISTENT_CACHE,
    "IGNORE_AIRCRAFT_ICAOS": IGNORE_AIRCRAFT_ICAOS,
    "NO_DUMP978_SEARCH": NO_DUMP978_SEARCH,
    "DISPLAY_ROTATE": DISPLAY_ROTATE,
    "PANEL_COLOR_ORDER": PANEL_COLOR_ORDER,
}
""" Dict of default settings """

advanced_LED_settings: dict = {
    "ADV_LED_PWM_LSB": ADV_LED_PWM_LSB,
    "ADV_LED_HARDWARE_MAPPING": ADV_LED_HARDWARE_MAPPING,
    "ADV_LED_ROW_ADDRESS_TYPE": ADV_LED_ROW_ADDRESS_TYPE,
    "ADV_LED_MULTIPLEXING": ADV_LED_MULTIPLEXING,
    "ADV_LED_SCAN_MODE": ADV_LED_SCAN_MODE,
    "ADV_LED_DISABLE_HARDWARE_PULSING": ADV_LED_DISABLE_HARDWARE_PULSING,
    "ADV_LED_INVERSE_COLORS": ADV_LED_INVERSE_COLORS,
    "ADV_LED_PANEL_TYPE": ADV_LED_PANEL_TYPE,
    "ADV_LED_PIXEL_MAPPER_CONFIG": ADV_LED_PIXEL_MAPPER_CONFIG,
    "ADV_LED_LIMIT_REFRESH_RATE": ADV_LED_LIMIT_REFRESH_RATE,
    "ADV_LED_DISABLE_BUSY_WAITING": ADV_LED_DISABLE_BUSY_WAITING,
    "ADV_LED_PWM_DITHER_BITS": ADV_LED_PWM_DITHER_BITS,
}
""" Dict for advanced RGB-Matrix settings """

CONFIG_MISSING: bool = False
main_logger.info("Loading configuration...")
config_version: None|str = None
try:
    from ruamel.yaml import YAML
    yaml = YAML()
except Exception:
    main_logger.warning("Failed to load required module \'ruamel.yaml\'. Configuration file cannot be loaded.")
    main_logger.info(">>> Using default settings.")
    CONFIG_MISSING = True
if not CONFIG_MISSING:
    try:
        config = yaml.load(open(CONFIG_FILE, 'r'))
    except Exception:
        main_logger.warning(f"Cannot find configuration file \'config.yaml\' in \'{CURRENT_DIR}\'")
        main_logger.info(">>> Using default settings.")
        CONFIG_MISSING = True
if not CONFIG_MISSING:
    try:
        config_version = config['CONFIG_VERSION']
    except KeyError:
        main_logger.warning("Warning: Cannot determine configuration version. This may not be a valid FlightGazer config file.")
        main_logger.info(">>> Using default settings.")
        CONFIG_MISSING = True

""" We do the next block to enable backward compatibility for older config versions.
In the future, additional settings could be defined, which older config files
will not have, so we attempt to load what we can and handle cases when the setting value is missing.
This shouldn't be an issue when FlightGazer is updated with the update script, but we still have to import the settings. """
if not CONFIG_MISSING:
    for setting_key in default_settings:
        try:
            globals()[f"{setting_key}"] = config[setting_key] # match setting key from config file with expected keys
        except Exception:
            # ensure we can always revert to default values
            globals()[f"{setting_key}"] = default_settings[setting_key]
            main_logger.warning(f"{setting_key} missing or failed to parse, using default value")
    main_logger.info(f"Loaded settings from configuration file. Version: {config_version}")
    del setting_key
    for advanced_key in advanced_LED_settings:
        try:
            globals()[f"{advanced_key}"] = config[advanced_key]
            main_logger.info(f"Detected advanced LED setting: \'{advanced_key}\'")
        except Exception:
            pass # these settings are not necessary to function
    del advanced_key
if config: del config

# Log the current operators database version
try:
    main_logger.info(f"Using operators database: {op.GENERATED}")
except AttributeError:
    # could be using the older version
    pass

if FASTER_REFRESH:
    LOOP_INTERVAL = 1

# =========== Global Variables =============
# ==========================================

general_stats: dict = {'Tracking': 0, 'Range': 0, 'Average': 0., 'Max': 0.}
""" General dump1090 stats (updated per loop).
`general_stats` = {`Tracking`, `Range`, `Average`, `Max`} """
general_stats_zeroed = general_stats.copy()
""" Use for reinitializing `general_stats` """
receiver_stats: dict = {'Gain': None, 'Noise': None, 'Strong': None}
""" Receiver stats (if available). None values for keys if data is unavailable.
`receiver_stats` = {`Gain`: float, `Noise`: float, `Strong`: percentage/float}.
If an airspy setup is detected, `Strong` is overloaded and represents the preamble filter level,
as float. """
DUMP1090_JSON: str | None = None
""" Where we're pulling dump1090 data from """
DUMP978_JSON: str | None = None
""" Where dump978 data is, if loaded """
session = requests.Session()
""" Session object to be used for the dump1090 polling. (improves response times by ~1.25x) """

# active plane stuff
relevant_planes: list[dict] = []
""" List of planes and associated stats found inside area of interest (refer to `main_loop_generator.dump1090_loop()` for keys) """
relevant_planes_approach_rate_tracking = deque(maxlen=5)
""" Sliding window history of `relevant_planes_list` data used for the plane selector algorithm.
Each entry is a list of dicts representing each plane with the keys `ID`, `SlantRange`, and `Timestamp`.
Cleared when there are no active planes in the area. """
focus_plane: str = ""
""" Current plane in focus, selected by `AirplaneParser.plane_selector()`. Defaults to an empty string when no active plane is selected. """
focus_plane_stats: dict = {}
""" Extracted stats for `focus_plane` from `relevant_planes`, done by `AirplaneParser.plane_selector()` """
focus_plane_TTL: int = 0
""" Assigned focus time limit (time to live) of the current `focus_plane` by the selection algorithm. """
focus_plane_infocus: int = 0
""" The cumulative loop time the current `focus_plane` has been in focus.
Note that this value can exceed `focus_plane_TTL` """
focus_plane_iter: int = 0
""" Variable that increments per loop when `AirplaneParser` is active. Resets to 0 when not. """
focus_plane_ids_scratch: set[str] = set()
""" Scratchpad of currently tracked planes (all IDs in `relevant_planes` at current loop).
Elements can be removed if plane count > 1 due to selector algorithm """
focus_plane_ids_discard: set[str] = set()
""" Scratchpad of previously tracked plane IDs during the duration of `AirplaneParser`'s execution.
Gets cleared when all possible planes have been cycled through. """
plane_latch_times: list[int] = [
    int(30 // LOOP_INTERVAL),
    int(20 // LOOP_INTERVAL),
    int(15 // LOOP_INTERVAL),
]
""" Precomputed table of latch times (loops) for plane selection algorithm. [2 planes, 3 planes, 4+ planes] """
focus_plane_api_results = deque([None] * 500, maxlen=500)
""" Additional API-derived information for `focus_plane` and previously tracked planes from the FlightAware API.
With a successful API call, the result is appended at the end of this deque.
Valid keys are {
`ID`, `Flight`, `Identity`, `Origin`, `OriginICAO`,
`Destination`, `DestinationICAO`, `OriginInfo`, `DestinationInfo`,
`Departure`, `Type`, `Diverted`, `Status`, `APIAccessed`}.
`OriginInfo` and `DestinationInfo` are lists in the order of [name, city] either as strings or None.
`Diverted` is a subdict either empty or with keys that can be seen in
`APIFetcher.get_API_results().flight_selector()`. """
api_results_waiting: bool = False
""" True if the API fetch thread is currently fetching a result, False otherwise.
Controls if other threads can trigger the API fetcher outside of the normal signaling chain. """
unique_planes_seen: list[dict] = []
""" List of nested dictionaries that tracks hex IDs of all plane flybys in a day.
Keys are {`ID`, `Time`, `Flyby`}. Multiple entries of the same `ID` can exist, `Time` needs to be compared. """
callsign_lookup_cache = deque([{}] * 100, maxlen=100)
""" Cache of previously looked up callsigns.
Newest entries are appended to the left of this deque.
Refer to `operator_lookup()` for valid keys. """
database_lookup_cache = deque([{}] * 1000, maxlen=1000)
""" Cache of aircraft data sourced from the database.
Newest entries are appended to the left of this deque. """
selection_override: bool = False
""" When an aircraft is within the 'high-priority' dome (0.4 nmi LOS)
this will be set to True and override the normal `focus_plane` until it leaves this area. """
super_far_plane: dict = {}
""" Data packet of the farthest plane that was detected beyond the `BEYOND_LOS_LIMIT` within the same day.
This is a dictionary with the same keys in `relevant_planes` with an added datetime
accessible with the `Datetime` key. This dictionary remains empty if nothing meets the required criteria.
This dictionary is reset at the end of the day with the `runtime_accumulators_reset()` function. """
unique_distant_planes = set()
""" Set of ICAO hexes of aircraft detected beyond `BEYOND_LOS_LIMIT`. """
plane_load: list[float] = [0., 0.]
""" Average amount of relevant planes as tracked by the selection algorithm [0],
and average duration the algorithm is in an active state in seconds [1] """
tracking_distress_call: str = ''
""" ICAO hex of a plane using squawk code 7500, 7600, or 7700.
By default this is an empty string. Controlled by `AirplaneParser`.
Used by the Display to override the callsign color. """

# display stuff
idle_data: dict = {'Flybys': "0", 'Track': "0", 'Range': "0"}
""" Formatted dict for our Display driver.
`idle_data` = {`Flybys`, `Track`, `Range`} """
idle_data_2: dict = {
    'SunriseSunset': "",
    'ReceiverStats': "",
    'WX_1': "",
    'WX_2': "",
    'RangeStats': "",
}
""" Additional formatted dict for our Display driver.
`idle_data_2` = {
    `SunriseSunset`, `ReceiverStats`,
    `WX_1`,`WX_2`, `RangeStats`
} """
active_data: dict = {}
""" Formatted dict for our Display driver. All strings unless noted.
`active_data` = {
    `Callsign`, `Origin`, `Destination`, `FlightTime`,
    `Altitude`, `Speed`, `Distance`, `Country`,
    `Latitude`, `Longitude`, `Track`, `VertSpeed`, `RSSI`
    `AircraftInfo`, `is_UAT` (bool)
} or `{}` """
active_plane_display: bool = False
""" Which scene to put on the display. False = clock/idle, True = active plane """
current_brightness: int = BRIGHTNESS
""" Commanded brightness level for the display; may be changed depending on settings
and altered by `brightness_controller()` """
is_night: bool = False
""" Flag to determine what brightness mode we're using.
Modified by `brightness_controller()` and only if that thread is running.
Read by the Display to control when to use the `ACTIVE_BRIGHTNESS` value based on
the `DISABLE_ACTIVE_BRIGHTNESS_AT_NIGHT` setting. """

# location stuff
rlat: float | None = None
""" Our location latitude """
rlon: float | None = None
""" Our location longitude """
LOCATION_IS_SET: bool = False
""" Convenience test to check if dump1090 was able to provide a site location.
(`rlat is not None and rlon is not None`). This is also useful to check if dump1090 was
ever connected at startup, however, other conditions would need to be tested to definitively
prove this. """
sunset_sunrise: dict = {"Sunrise": None, "Sunset": None}
""" Sunrise and sunset times for our location in datetime format.
Updated every day at midnight via the scheduler. Defaults to None if times cannot be determined. """
CURRENT_IP = ""
""" IP address of device running this script """

# runtime stuff
#--- flags
DUMP1090_IS_AVAILABLE: bool = False
""" If we fail to load dump1090, set to False and continue. Set to True when connected to dump1090.
This is also changed to False when the watchdog kicks in. """
flyby_stats_present: bool = False
""" Flag to check if we can write to `FLYBY_STATS_FILE`, initialized to False """
ENHANCED_READOUT_INIT: bool = False
""" State of `ENHANCED_READOUT` after successfully parsing settings file and checking API.
This mainly is used when `FOLLOW_THIS_AIRCRAFT` is set to a valid hex ID or when
`ENHANCED_READOUT_AS_FALLBACK` is also enabled. """
CLOCK_CENTER_ENABLED: bool = False
""" True when CLOCK_CENTER_ROW is not None """
CLOCK_CENTER_ROW_2ROWS: bool = False
""" True when `CLOCK_CENTER_ROW` is set to use two rows """
USING_FILESYSTEM: bool = False
""" True if we are directly accessing the dump1090 json via the local file system instead of through the network """
USING_FILESYSTEM_978: bool = False
""" True if we are directly accessing dump978 json from the file system """
USING_THREADPOOL: bool = False
""" Enabled when both dump1090 and dump978 are available; also indicates the threadpool is available """
is_readsb: bool = False
""" Tweak text output if we're connected to wiedehopf's readsb instead of dump1090 """
is_airspy: bool = False
""" Tweak outputs if we're connected to an airspy setup """
really_active_adsb_site: bool = False
""" Indicates that the currently connected dump1090 instance encounters a lot of traffic.
Formerly controlled the rare event log printout. Set by `runtime_accumulators_reset()` """
really_really_active_adsb_site: bool = False
""" You like planes, bro? """
dump1090_receiver_version: str = ''
""" What version of dump1090 we're connected to as read from the `receiver.json` file. """
dump1090: str = "readsb" if is_readsb else "dump1090"
""" dump1090 or readsb """
CPU_TEMP_SENSOR: str | None = None
""" CPU temperature sensor present on system """
FOLLOW_THIS_AIRCRAFT_SPOTTED: bool = False
""" Flag to indicate that the aircraft we are following is currently in range.
This latches to True for the rest of the day. """
state_json: str | None = None
""" Path to the state file as a `Path` object. None if `export_FlightGazer_state()` thread is not running. """
DATABASE_CONNECTED: bool = False
""" True if the connection to the database is valid, False otherwise. """
range_too_large: bool = False
""" True if the designated combination of `RANGE` and `HEIGHT_LIMIT` is too large for the traffic in the area.
Controlled by `AirplaneParser()` """
combined_feed: bool = False
""" True if it's determined this dump1090 instance is being used with multiple sites.
Controlled by `DistantDeterminator()` """
EXITED: bool = False
""" Flag used to prevent the cleanup routine running again in the extra rare case multiple signal handlers run. """
#--- API stuff
# Note: capital "API" in the leading position indicate bools, lowercase "api" are other types
api_hits: list[int] = [0, 0, 0, 0]
""" [successful API returns, failed API returns, no data returned, cache hits] """
API_daily_limit_reached: bool = False
""" This flag will be set to True if we reach `API_DAILY_LIMIT`. """
api_usage_cost_baseline: float = 0.
""" API usage when we first started FlightGazer, and updated at around midnight. """
estimated_api_cost: float = 0.
""" API usage so far in the day. Resets at midnight. """
API_cost_limit_reached: bool = False
""" Flag to indicate we hit the defined cost limit. """
API_schedule_triggered: bool = False
""" Flag that indicates that the API should not be called at the current time. (True = no API calls) """
api_cache = None
""" Cache handler object for interfacing with the long-term API results database.
Initialized to `None` until the API is confirmed to work """
api_session = requests.Session()
""" Session used for the FA API """
api_init_wait_event = threading.Event()
""" Tell the main thread to wait until the API is validated to work. """
WX_API_data: dict = {}
""" Results from the weather API. Empty dict if API is not in use, fails at start, or data gets invalidated.
Keys (prepare to handle `None` for all of these):
    `site_name`, `condition`, `condition_desc`, `temp`,
    `humidity`, `dew_point`, `wind_speed`, `wind_dir`, `wind_gust`,
    `ceiling`, `cloudiness`, `visibility`, `altitude`,
    `pressure`, `pressure_raw`, `response_time`,
    `temp_unit`, `wind_speed_unit`, `distance_unit`,
    `pressure_unit`, `ceiling_elevation_unit`,
    `API_key`, `successful_calls`, `failed_calls`, `timestamp`
"""
API_cache_present: bool = False
""" True if the API persistent cache is available and present. """
api_db_performance: list = [0, 0, 0, 0., 0., 0, 0]
""" Info about how the API cache is performing.
[Total queries, queries with no result, general failures,
average response time (ms), last response time (ms), total commits,
queries with returned data] """
#--- running stats
process_time: list[float] = [0., 0. ,0. ,0.]
""" [dump1090 response, filter data, API response, frame render] ms """
selection_events: int = 0
""" Track amount of times the plane selector is triggered. """
high_priority_events: int = 0
""" Count of how many selection overrides were triggered """
algorithm_daily_runtime: int = 0
""" Time in seconds the algorithm has been in use today, based on cumulative loop counts.
As reference, a `really_really_active_adsb_site` can have a value up to 16 hours. """
process_time2: list[float] = [0., 0., 0., 0.]
""" [time to print last console output, format data, json deserializing, json serializing] ms """
runtime_sizes: list[int] = [0, 0, 0]
""" Actual debug info: [dump1090 json size, total data processed, api data transferred] bytes """
dump1090_json_age: list[float] = [0., 0.]
""" Age (seconds) of the [dump1090_json, dump978_json] between when it was written and after we polled and processed (not filtered) it.
This is used for accurate location projections for planes and for controlling drift.
If not using the filesystem, there is added uncertainty due to differences between the local system's and remote system's time.
If `determined_time_offset` is able to be calculated, readouts (Interactive display, state file) will be shown with this correction factor,
but the values in this list will remain unmodified. """
lockstep_corrector: float = 0.
""" Time in seconds to correct drift between this script's loop and the update of the dump1090 json.
Controlled by `synchronizer()` """
determined_time_offset: float = 0.
""" Derived difference in time between this running instance and the dump1090 instance. Controlled by `synchonizer()` """
display_fps: float = 0.
""" FPS of the display animator """
achievement_time: str | None = None
""" Gameing. """
database_stats: list = [0, 0, 0, 0., 0.]
""" Info about how the database is performing.
[Total queries, queries with no result, failed queries, average response time (ms), last response time (ms)] """
database_ver: str | None = None
""" Current version of the database. None if there's no connection to the database. """
resource_usage: list = [0., 0., None]
""" [CPU (normalized) and memory usage (MiB) of this running process, along with CPU temp (None if not available)] """
determination_symphony: int = 0
""" How long we've been tracking distant aircraft, in seconds. Cumulative until reset at midnight.
*「大きく開(ひら)いたdistance」* """
#--- watchdog control and counters
dump1090_failures: int = 0
""" Track amount of times we fail to read dump1090 data. """
dump1090_failures_to_watchdog_trigger: int = 20
""" Number of times that we fail to read dump1090 data before triggering the watchdog. """
watchdog_triggers: int = 0
""" Track amount of times the watchdog is triggered. If this amount exceeds
`watchdog_setpoint`, permanently disable watching dump1090 for this session. """
watchdog_setpoint: int = 3
""" How many times the watchdog is allowed to be triggered before permanently disabling dump1090 tracking """
display_failures: int = 0
""" Track how many times the display broke """

# hashable objects for our cross-thread signaling
DATA_UPDATED: str = "updated-data"
PLANE_SELECTED: str = "plane-in-range"
FORCE_REFRESH_API: str = "api-result-stale"
PLANE_SELECTOR_DONE: str = "there-is-plane-data"
LOOP_WORK_COMPLETE: str = "loop-done"
END_THREADS: str = "terminate"
KICK_DUMP1090_WATCHDOG: str = "kick-watchdog"
REALLY_FAR_PLANE: str = "woah-faraway"
REALLY_FAR_PLANE2: str = "back-to-normal"
MIDNIGHT_RESET: str = "midnight"

# define our units and multiplication factors (based on aeronautical units)
# this has to be done right after reading the config file
distance_unit: str = "nmi"
altitude_unit: str = "ft"
speed_unit: str = "kt"
distance_multiplier: float = 1
altitude_multiplier: float = 1
speed_multiplier: float = 1

match UNITS:
    case 1: # metric
        distance_unit = "km"
        altitude_unit = "m"
        speed_unit = "km/h"
        distance_multiplier = 1.852
        altitude_multiplier = 0.3048
        speed_multiplier = 1.85184
        main_logger.info("Using metric units (km, m, km/h)")
    case 2: # U.S customary
        distance_unit = "mi"
        speed_unit = "mph"
        distance_multiplier = 1.150779
        speed_multiplier = 1.150783
        main_logger.info("Using U.S. customary units (mi, ft, mph)")
    case _:
        main_logger.info("Using default aeronautical units (nmi, ft, kt)")

# =========== Program Setup I ==============
# =============( Utilities )================

def cleanup() -> None:
    """ Shutdown procedures taken before we exit. Needs to be run inside of a signal handler. """
    global EXITED
    if not EXITED:
        EXITED = True
    else:
        main_logger.critical("Shutdown routine already ran, nothing to do. FlightGazer should exit shortly...")
        return

    exit_time = datetime.datetime.now()
    clean_start = time.perf_counter()
    wait_limit = 0.1 # sec
    end_time = round(time.monotonic() - START_TIME, 3)
    systemd_notify('STATUS=Shutdown.')
    systemd_notify('STOPPING=1')
    # write to the console (done this way to prevent reentrancy (is that even a word?))
    try:
        os.write(sys.stdout.fileno(), str.encode(f"\n- Exit signal commanded at {exit_time}\n"))
        os.write(sys.stdout.fileno(), str.encode(f"  Script ran for {timedelta_clean(end_time)}\n"))
        os.write(sys.stdout.fileno(), str.encode("Shutting down... "))
    except OSError as e:
        main_logger.error(f"{e}: Could not write to stdout! (Controlling terminal probably no longer exists)")
    # shutdown all threads
    dispatcher.send(message='', signal=END_THREADS, sender=sigterm_handler)
    if USING_THREADPOOL: data_threadpool.shutdown(wait=False, cancel_futures=True)
    EXIT_EVENT.set()
    session.close()
    if API_KEY: api_session.close()
    # final cleanup
    flyby_stats()
    if DATABASE_CONNECTED: db.close()
    if API_cache_present: api_cache.close()
    if is_posix:
        faulthandler.disable()
    FAULTDUMP.unlink(missing_ok=True)
    if state_json:
        state_json.unlink(missing_ok=True)
        write_bad_state_semaphore(False)
    if super_far_plane and not combined_feed:
        event_logger.info("FlightGazer was shutting down, so before exiting there's this:")
        dxing_log()
    main_logger.info(f"- Exit signal commanded at {exit_time}")
    main_logger.info(f"  Script ran for {timedelta_clean(end_time)}")
    try:
        os.write(sys.stdout.fileno(), b"Done.\n")
    except OSError:
        pass
    clean_end = time.perf_counter()
    finish = wait_limit - (clean_end - clean_start)
    if finish > 0:
        time.sleep(finish)
    main_logger.info("FlightGazer is shut down.")

def sigterm_handler(signum, frame):
    """ Exiting normally. """
    signal.signal(signum, signal.SIG_IGN) # ignore additional signals
    # unlink the other handler
    if is_posix:
        signal.signal(signal.SIGHUP, signal.SIG_DFL)
    cleanup()
    systemd_notify('EXIT_STATUS=0')
    sys.exit(0)

def abnormal_handler(signum, frame):
    """ Not exiting cleanly, something upstream probably stopped working """
    signal.signal(signum, signal.SIG_IGN)
    # don't let the other handler catch these as we're already exiting
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    if is_posix:
        signal.signal(signal.SIGHUP, signal.SIG_DFL)
    sigdesc = signal.Signals(signum).name
    main_logger.critical(f"Caught signal {sigdesc} ({signum}), attempting to cleanly shut down...")
    cleanup()
    systemd_notify('EXIT_STATUS=1')
    sys.exit(1)

def register_signal_handler(loop, handler, signal, sender) -> None:
    """ Thread communication enabler. """
    def dispatcher_receive(message):
        loop.call_soon_threadsafe(handler, message)
    dispatcher.connect(dispatcher_receive, signal=signal, sender=sender, weak=False)

def schedule_thread() -> None:
    """ Our schedule runner """
    while True:
        main_scheduler.run_pending()
        time.sleep(1)

def cls() -> None:
    """ Clear the console when using a terminal """
    # recipe is as follows:
    # \x1b - escape character
    # c - reset the terminal (may have side-effects and may not be supported)
    # [3J - clear screen and scrollback buffer (fallback)
    # [H - move cursor to top left corner
    # [2J - clear screen
    _ = sys.stdout.write("\x1bc\x1b[3J\x1b[H\x1b[2J")
    sys.stdout.flush()

def timedelta_clean(timeinput: datetime.datetime) -> str:
    """ Cleans up time deltas without the microseconds. """
    delta_time = datetime.timedelta(seconds=timeinput)
    return f"{delta_time}".split(".")[0]

def relative_direction(**kwargs) -> tuple[str, float]:
    """ Gets us the plane's relative cardinal direction in respect to our location. Also returns actual degrees.
    Supply a `rdir` angle value to skip internal calculation. If `rdir` is None, supply `lat0`, `lon0`, `lat1`, `lon1`.
    Sourced from here: https://gist.github.com/RobertSudwarts/acf8df23a16afdb5837f?permalink_comment_id=3070256#gistcomment-3070256 """
    dirs = ['N ', 'NE', 'E ', 'SE', 'S ', 'SW', 'W ', 'NW'] # note the spaces for 1 letter directions, don't remove
    d = kwargs.get('rdir')
    if d is None:
        try:
            d = math.atan2(
                (kwargs['lon1'] - kwargs['lon0']),
                (kwargs['lat1'] - kwargs['lat0'])
                ) * (180 / math.pi)
        except Exception:
            return "", 0.
    ix = round(d / (360. / len(dirs)))
    return dirs[ix % len(dirs)], round(d % 360, 1)

def greatcircle(lat0: float, lon0: float, lat1: float, lon1: float) -> float:
    """ Calculates distance between two points on Earth based on their latitude and longitude.
    (returns value based on selected units) """
    # NB: it's slighty faster to not use `math.radians()`
    lat0 = lat0 * math.pi / 180.0
    lon0 = lon0 * math.pi / 180.0
    lat1 = lat1 * math.pi / 180.0
    lon1 = lon1 * math.pi / 180.0
    # Earth arithmetic mean radius defined by the IUGG in nautical miles = 3440
    earth_radius = 3440 * distance_multiplier
    return round(
        earth_radius
        * math.acos(
            math.sin(lat0) * math.sin(lat1)
            + math.cos(lat0) * math.cos(lat1) * math.cos(abs(lon1 - lon0))
        ), 6
    )

def strfdelta(tdelta, fmt='{D:02}d {H:02}h {M:02}m {S:02}s', inputtype='timedelta') -> str:
    """Convert a datetime.timedelta object or a regular number to a custom-
    formatted string, just like the stftime() method does for datetime.datetime
    objects. Modified from https://stackoverflow.com/a/42320260

    The fmt argument allows custom formatting to be specified.  Fields can
    include seconds, minutes, hours, days, and weeks.  Each field is optional.

    Some examples:
    >>> '{D:02}d {H:02}h {M:02}m {S:02}s' --> '05d 08h 04m 02s' (default)
    >>> '{W}w {D}d {H}:{M:02}:{S:02}'     --> '4w 5d 8:04:02'
    >>> '{D:2}d {H:2}:{M:02}:{S:02}'      --> ' 5d  8:04:02'
    >>> '{H}h {S}s'                       --> '72h 800s'

    The inputtype argument allows tdelta to be a regular number instead of the
    default, which is a datetime.timedelta object.  Valid inputtype strings:
        's', 'seconds',
        'm', 'minutes',
        'h', 'hours',
        'd', 'days',
        'w', 'weeks'
    """

    # Convert tdelta to integer seconds.
    match inputtype:
        case 'timedelta':
            remainder = int(tdelta.total_seconds())
        case 's' | 'seconds':
            remainder = int(tdelta)
        case 'm' | 'minutes':
            remainder = int(tdelta)*60
        case 'h' | 'hours':
            remainder = int(tdelta)*3600
        case 'd' | 'days':
            remainder = int(tdelta)*86400
        case 'w' | 'weeks':
            remainder = int(tdelta)*604800

    f = Formatter()
    desired_fields = [field_tuple[1] for field_tuple in f.parse(fmt)]
    possible_fields = ('W', 'D', 'H', 'M', 'S')
    constants = {'W': 604800, 'D': 86400, 'H': 3600, 'M': 60, 'S': 1}
    values = {}
    for field in possible_fields:
        if field in desired_fields and field in constants:
            values[field], remainder = divmod(remainder, constants[field])
    return f.format(fmt, **values)

def match_commandline(command_search: str, process_name: str) -> list:
    """ Find all processes associated with a command line and process name that matches the given inputs.
    Returns a list of dictionaries of matching processes.
    Perfect for making sure only a single running instance of this script is allowed. """
    list_of_processes = []

    # iterate over all running processes
    iter_ = 0
    start = time.perf_counter()
    for proc in psutil.process_iter():
       iter_ += 1
       try:
           pinfo = proc.as_dict(attrs=['pid', 'name', 'create_time'])
           cmdline = proc.cmdline()
           # check if process name contains the given string in its command line
           if any(command_search in position for position in cmdline) and process_name in pinfo['name']:
               list_of_processes.append(pinfo)
       except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
           pass
    psutil.process_iter.cache_clear() # psutil 6.0+; we don't need the cache
    end = round((time.perf_counter() - start) * 1000, 3)
    main_logger.debug(f"Checked {iter_} processes in {end} ms. Found {len(list_of_processes)} matching process(es).")

    return list_of_processes

def get_ip() -> None:
    """ Gets us our local IP. Modified from my other project `UNRAID Status Screen`.
    Modifies the global `CURRENT_IP` """
    global CURRENT_IP
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(0)
    try:
        s.connect(('10.254.254.254', 1)) # doesn't even need to connect
        IP = s.getsockname()[0]
    except Exception:
        IP = ""
    finally:
        s.close()
    CURRENT_IP = IP

def api_limiter_reached() -> bool:
    """ Convenience function that returns True if *any* of the API limiters (`API_daily_limit_reached`,
    `API_cost_limit_reached`, `API_schedule_triggered`) are reached. """
    return (API_daily_limit_reached or API_cost_limit_reached or API_schedule_triggered)

def dict_lookup(list_of_dicts: list, key: str, search_term: str) -> dict | None:
    """ Fastest way to search a list of dictionaries for a key-value pair and extracting the dictionary.
    Returns first result.
    Slightly modified for better resilience in exchange for a bit of performance.
    Source: https://stackoverflow.com/a/48958217 """
    if not search_term: return None
    try:
        for dict_ in [x for x in list_of_dicts if x.get(key) == search_term]:
            return dict_
        return None
    except Exception:
        return None

def strip_accents(s: str, skip_fallback: bool = False) -> str:
    """ This is for the display as it (usually) cannot handle glyphs outside of ASCII.
    Falls back to substituting an underscore if the resultant string isn't fully ASCII,
    unless `skip_fallback` is True. This can also de-Zalgo text as a neat side-effect.
    ### Examples:
    >>> Manhattan Café -> Manhattan Cafe
    >>> Matikanetannhäuser -> ̶M̶a̶m̶b̶o̶  Matikanetannhauser
    >>> bröther may i have some ōâtš -> brother may i have some oats
    >>> “Peau Vavaʻu” -> _Peau Vava_u_

    ### References
    https://stackoverflow.com/a/518232 """
    s = ''.join(c for c in unicodedata.normalize('NFD', s)
                    if unicodedata.category(c) != 'Mn')
    if skip_fallback or s.isascii():
        return s
    else:
        return ''.join([s_ if s_.isascii() else "_" for s_ in s])

def dxing_log() -> None:
    """ If `super_far_plane` has data, print the contents to the log. """
    if not super_far_plane or combined_feed: return
    data0 = []
    dis = super_far_plane['Distance'] / distance_multiplier
    if dis >= 450:
        data0.append("*** Frame this and tell everyone! *** ")
    elif 400 <= dis < 450:
        data0.append("Call yourself the DXing master, ")
    elif 340 < dis < 400:
        data0.append("Absolutely insane! ")
    else:
        data0.append("Exciting! ")
    data0.append(f"\'{super_far_plane['Flight']}\' ({super_far_plane['ID']}, {super_far_plane['Country']}) ")
    data0.append(f"was detected {round(super_far_plane['Distance'], 3)} {distance_unit} away ")
    data0.append(f"({super_far_plane['Latitude']}, {super_far_plane['Longitude']}) on ")
    data0.append(f"{super_far_plane['Datetime'].strftime('%Y-%m-%d %H:%M:%S')}.")
    if dis >= 450:
        event_logger.error(f"{''.join(data0)}")
    elif 400 <= dis < 450:
        event_logger.warning(f"{''.join(data0)}")
    else:
        event_logger.info(f"{''.join(data0)}")
    dx_altitude = super_far_plane['Altitude'] / altitude_multiplier
    if dx_altitude < 10000:
        event_logger.info(">>> Note: The aircraft was at a low altitude, please cross-check with 3rd party sources to validate the position.")
    freeze_frame_packet(super_far_plane, show_distance=False)
    event_logger.info(
        "Time spent detecting distant aircraft today: "
        f"{strfdelta(determination_symphony, fmt='{H:02}:{M:02}:{S:02}', inputtype='s')}, "
        f"total distant aircraft: {len(unique_distant_planes)}"
    )
    if 3600 <= determination_symphony < 7200:
        event_logger.info("There was notably widespread atmospheric ducting this day!")
    elif 7200 <= determination_symphony < 14400:
        event_logger.info("There was extensively widespread atmospheric ducting this day!")
    elif 14400 <= determination_symphony < 21600:
        event_logger.info("There was absolutely insane ducting this day! Did the atmosphere open up a wormhole for you?")
    elif determination_symphony >= 21600:
        event_logger.warning("Incredible, it looks like you unlocked the atmosphere with how much ducting happened today!")

def freeze_frame_packet(packet: dict, show_distance: bool) -> None:
    """ Print the current plane data to the event log. """
    event_logger.info("Freeze-frame data:")
    data1 = []
    data1.append("   DESC: ")
    if (pdesc := packet['AircraftDesc']):
        data1.append(f"\"{pdesc}\"")
    else:
        data1.append("N/A")
    if (icaot := packet['ICAOType']):
        data1.append(f" ({icaot})")
    if (regs := packet['Registration']):
        data1.append(f", REG: {regs}")
    if packet['TrackingFlag'] != "None":
        data1.append(f" ({packet['TrackingFlag']} aircraft)")
    data1.append(" | OWNER: ")
    if (own := packet['Owner']):
        data1.append(f"{own}")
    else:
        data1.append("N/A")
    data1.append(" | OPERATOR: ")
    if (ope := packet['Operator']):
        data1.append(f"{ope}")
    else:
        data1.append("N/A")
    if (opea := packet['OperatorAKA']):
        data1.append(f" (a.k.a. \"{opea}\")")

    event_logger.info(f"{''.join(data1)}")
    if show_distance:
        event_logger.info(f"   DIST: {round(packet['Distance'], 3)} {distance_unit} ({packet['Latitude']}, {packet['Longitude']})")
    event_logger.info(
        f"   SPD: {packet['Speed']} {speed_unit} | HDG: {packet['Track']} | "
        f"DIR: {packet['DirectionDegrees']} ({packet['Direction'].strip()}) | ELV: {round(packet['Elevation'], 3)} deg | "
        f"ALT: {packet['Altitude']} {altitude_unit} ({packet['VertSpeed']} {altitude_unit}/min)"
        f" | RSSI: {packet['RSSI']} dBFS ({packet['Source']})"
    )

def extract_API_results(API_results: list, ID: str, no_trigger=True) -> dict | None:
    """ Extract the API result corresponding to the given `ID` and with a
    timestamp no older than `FLYBY_STALENESS`.
    Returns `None` if no match, encounters some kind of error, or `ID`
    is Falsy. This function will also trigger the API fetcher if it encounters
    a stale API result, unless `no_trigger` is False. """
    if not ID:
        return None
    reference_time = time.monotonic()
    try:
        for result_ in reversed(API_results):
            if result_ is not None and ID == result_['ID']:
                if (reference_time - result_['APIAccessed'] < (FLYBY_STALENESS * 60)):
                    return result_
                else: # don't use stale API results
                    # force the API fetcher to refresh the result
                    # see the "Thread Signaling Layout" docstring on how this is handled
                    if not api_limiter_reached() and not no_trigger:
                        dispatcher.send(message='', signal=FORCE_REFRESH_API, sender=extract_API_results)
                        main_logger.debug("Encountered stale API result for "
                                    f"\'{ID}\', triggering API fetcher.")
                    return None
            elif result_ is None:
                return None
    except Exception as e:
        # very rare times the deque mutates during iteration and throws a RuntimeError.
        # Don't want to bother with locks and stuff so we just try again when this is run
        # at next loop
        if VERBOSE_MODE:
            main_logger.exception(f"{e}")
        return None
    return None

def clock_center_cycler() -> None:
    """ Thread that manually controls what the center row of the clock is showing.
    Cycles through all valid options for `CLOCK_CENTER_ROW` every 10 seconds. """
    global CLOCK_CENTER_ROW
    times_cycled = 0
    def hook_line_and_syncer() -> float:
        """ Do a rough synchonization so that the changeover occurs when seconds end in 0.
        Real small detail at least someone might notice. Returns time taken to sync.
        Note: this can return a few milliseconds before :00 and this is actually somewhat ideal
        as this switches the center row option before the next frame renders (a ~100ms window). """
        step = 0.01
        start = time.perf_counter()
        time_int = datetime.datetime.now()
        unsync = 0
        while round(time_int.second + (time_int.microsecond / 1e6), 1) % 10 != 0:
            time.sleep(step)
            unsync += step
            time_int = datetime.datetime.now()
            if unsync > 10: # failed to sync, break out
                return 0.
        return time.perf_counter() - start

    main_logger.debug("Cycler thread started and synchronizing to trigger when seconds end in zero.")
    sync_time = hook_line_and_syncer()
    main_logger.debug(f"Waited {round(sync_time, 3)} seconds. See you in an hour (or less).")
    compensation = 0.
    options_wx = deque([1, 2, 3, 4, 5, 6])
    options_no_wx = deque([1, 2, 3, 6])
    if WX_API_data:
        opt = options_wx
    else:
        opt = options_no_wx
    while True:
        time.sleep(10 - compensation)
        start = time.perf_counter()
        if not DISPLAY_IS_VALID:
            main_logger.debug("Center row cycler has exited as the display is no longer valid.")
            return
        opt.rotate(-1)
        desired = opt[0]
        CLOCK_CENTER_ROW['ROW1'] = desired

        times_cycled += 1
        compensation = time.perf_counter() - start # try to reduce drift
        if compensation >= 10:
            compensation = 0
        # drift will naturally occur; every hour, resync to keep us
        # within the animation frame window and account for any updates to the system clock
        # or, take advantage when the display is in active mode and we can't see the clock
        if (
            (
                times_cycled >= 180
                and active_plane_display
            )
            or times_cycled == 360
        ):
            main_logger.debug("Center row cycler resyncing.")
            sync_time = hook_line_and_syncer()
            main_logger.debug("Resynced the center row cycler, waited "
                              f"{round(sync_time, 3)} seconds")
            times_cycled = 0

# =========== Program Setup II =============
# ========( Initialization Tools )==========

def probe1090() -> tuple[str | None, str | None]:
    """ Determines which json exists on the system. Returns `JSON1090_LOCATION` and its base `URL`
    If `PREFER_LOCAL` is enabled, this function will try to see if it can access dump1090 from the local
    file system and use that if it works first. When this happens, `USING_FILESYSTEM` flag will be set. """
    global USING_FILESYSTEM
    if PREFER_LOCAL and is_posix:
        # file locations sourced from https://raw.githubusercontent.com/wiedehopf/tar1090/master/install.sh
        file_locations = [
            "/run/readsb",
            "/run/dump1090-fa",
            "/run/adsb-feeder-ultrafeeder/readsb", # ultrafeeder/adsb.im setups
            "/run/dump1090",
            "/run/dump1090-mutability", # Pi24 uses this
            "/run/adsbexchange-feed",
            "/run/shm", # AirNav's rbfeeder
        ]
        for _, json_1090 in enumerate(file_locations):
            if Path(json_1090, "aircraft.json").is_file():
                USING_FILESYSTEM = True
                main_logger.info("A local working dump1090 instance was found running on this system.")
                return json_1090 + '/aircraft.json', json_1090
        main_logger.debug("No local running instance of dump1090 present on the system, falling back to using the network.")

    locations = [
        CUSTOM_DUMP1090_LOCATION,
        "http://localhost/tar1090",
        "http://localhost/skyaware",
        "http://localhost/dump1090-fa",
        "http://localhost:1090",
        "http://localhost:8080",
    ]

    for json_1090 in locations:
        if EXIT_EVENT.is_set():
            break
        if not json_1090:
            continue
        try:
            test1 = requests.get(f"{json_1090}/data/aircraft.json", headers=USER_AGENT, timeout=0.5)
            test1.raise_for_status()
            return json_1090 + '/data/aircraft.json', json_1090
        except Exception:
            continue
    return None, None

def probe978() -> str | None:
    """ Check if dump978 exists and returns its `URL` or None if not found.
    Will also set `USING_FILESYSTEM_978` when it detects a local dump978 setup. """
    global USING_FILESYSTEM_978
    if PREFER_LOCAL and is_posix:
        file_locations = [
            "/run/skyaware978",
            "/run/adsb-feeder-dump978/skyaware978",
            "/run/adsbexchange-978",
        ]
        for _, json_978 in enumerate(file_locations):
            if Path(json_978, "aircraft.json").is_file():
                USING_FILESYSTEM_978 = True
                main_logger.info("A local working dump978 instance was found running on this system.")
                return json_978 + '/aircraft.json'
        main_logger.debug("No local running instance of dump978 present on the system, falling back to using the network.")

    locations = [
        CUSTOM_DUMP978_LOCATION,
        "http://localhost:8978",
        "http://localhost/skyaware978",
        "http://localhost:1091/skyaware978",
        "http://localhost/dump978",
        "http://localhost:9780/skyaware978"
    ]

    for json_978 in locations:
        if EXIT_EVENT.is_set():
            break
        if not json_978:
            continue
        try:
            test1 = requests.get(json_978 + '/data/aircraft.json', headers=USER_AGENT, timeout=0.5)
            test1.raise_for_status()
            return json_978 + '/data/aircraft.json'
        except Exception:
            continue

    return None

def dump1090_check() -> None:
    """ Checks what dump1090 we have available upon startup. If we can't find it, just become a clock. """
    global DUMP1090_JSON, URL, DUMP978_JSON, DUMP1090_IS_AVAILABLE
    if CUSTOM_DUMP1090_LOCATION:
        main_logger.info(f"Custom dump1090 location is set: \'{CUSTOM_DUMP1090_LOCATION}\'")

    attempts = 4
    sleep_sec = 10
    sleep_tick = 0.25
    sleep_step = int(sleep_sec // sleep_tick)
    sleep_count = 0
    for wait in range(1, attempts + 1):
        tries = attempts - wait
        DUMP1090_JSON, URL = probe1090()
        if DUMP1090_JSON is not None:
            if URL == CUSTOM_DUMP1090_LOCATION:
                main_logger.info("Successfully found dump1090 at the custom location.")
            else:
                if CUSTOM_DUMP1090_LOCATION:
                    main_logger.info(f"Found a different dump1090 instance instead, at \'{URL}\'")
                else:
                    main_logger.info(f"Found dump1090 at \'{URL}\'")
            DUMP1090_IS_AVAILABLE = True
            return
        else:
            if tries > 0:
                main_logger.info("Could not find dump1090 json. dump1090 may not be loaded yet. "
                                f"Waiting 10 seconds and trying {tries} more time(s).")
                while (not EXIT_EVENT.is_set() and sleep_count < sleep_step):
                    time.sleep(sleep_tick)
                    if EXIT_EVENT.is_set():
                        break
                    sleep_count += 1
                if EXIT_EVENT.is_set():
                    main_logger.debug("Quitting dump1090 search...")
                    return
                sleep_count = 0

    if DUMP1090_JSON is None:
        DUMP1090_IS_AVAILABLE = False
        if DISPLAY_IS_VALID:
            main_logger.error("dump1090 not found. This will just be a cool-looking clock until this program is restarted.")
            write_bad_state_semaphore(True)
        else:
            main_logger.critical("dump1090 not found. Additionally, screen resources are missing!")
            # no need to write the semaphore here, it's done by the main thread

def dump978_check() -> None:
    """ Check for dump978 as well. (should be run concurrently with `dump1090_check()` to save on load times)"""
    global DUMP978_JSON
    if CUSTOM_DUMP978_LOCATION:
        main_logger.info(f"Custom dump978 location is set: \'{CUSTOM_DUMP978_LOCATION}\'")

    attempts = 3
    sleep_sec = 10
    sleep_tick = 0.25
    sleep_step = int(sleep_sec // sleep_tick)
    sleep_count = 0
    for wait in range(1, attempts + 1):
        tries = attempts - wait
        json_978 = probe978()
        if json_978 is not None:
            if USING_FILESYSTEM_978:
                json978str = f"{json_978[:-14]}"
            else:
                json978str = f"{json_978[:-19]}"

            if json978str == CUSTOM_DUMP978_LOCATION:
                main_logger.info("Successfully found dump978 at the custom location.")
            else:
                if CUSTOM_DUMP978_LOCATION:
                    main_logger.info(f"Found a different dump978 instance instead, at \'{json978str}\'")
                else:
                    main_logger.info(f"Found dump978 at \'{json978str}\'")
            DUMP978_JSON = json_978
            return
        else:
            if tries > 0:
                main_logger.info("Could not find dump978 json. dump978 may not be loaded yet. "
                                f"Waiting 10 seconds and trying {tries} more time(s).")
                while (not EXIT_EVENT.is_set() and sleep_count < sleep_step):
                    time.sleep(sleep_tick)
                    if EXIT_EVENT.is_set():
                        break
                    sleep_count += 1
                if EXIT_EVENT.is_set():
                    main_logger.debug("Quitting dump978 search...")
                    return
                sleep_count = 0

    if not json_978:
        main_logger.info("Failed to find dump978. No UAT data will be used this session.")
    DUMP978_JSON = json_978

def read_1090_config(initialize: bool = True) -> None:
    """ Gets us our location (if it's configured) and what ADS-B decoder we're attached to.
    Not passing a bool assumes this is the first time this function is run (at startup) """
    global rlat, rlon, dump1090_receiver_version, is_readsb, LOCATION_IS_SET
    if not DUMP1090_IS_AVAILABLE: return
    try:
        if USING_FILESYSTEM:
            with open(Path(URL, "receiver.json"), 'rb') as receiver_file:
                receiver = json.load(receiver_file)
        else:
            receiver_req = session.get(URL + '/data/receiver.json', headers=USER_AGENT, timeout=5)
            receiver_req.raise_for_status()
            receiver = receiver_req.json()

        rlat_last = rlat
        rlon_last = rlon
        version_last = dump1090_receiver_version

        # avoid printing this every time we run this function
        if 'version' in receiver and receiver['version'] != version_last:
            dump1090_receiver_version = receiver['version']
            if version_last:
                main_logger.info("Detected a different ADS-B receiver version.")
            main_logger.info(f"ADS-B receiver version: \'{dump1090_receiver_version}\'")
            if 'wiedehopf' in (dump1090_receiver_version or '').lower():
                is_readsb = True
                main_logger.debug("Connected to readsb!")
        elif not 'version' in receiver:
            main_logger.warning("Connected to an unknown ADS-B decoder type. (could not determine version)")

        if 'lat' in receiver: # should be present if location is set
            LOCATION_IS_SET = True
            if receiver['lat'] != rlat_last or receiver['lon'] != rlon_last:
                rlat = float(receiver['lat'])
                rlon = float(receiver['lon'])
                main_logger.info("Location updated.")
                main_logger.debug(f">>> ({rlat}, {rlon})")
                if rlat_last is not None:
                    d_move = greatcircle(rlat_last, rlon_last, rlat, rlon)
                    d_cardinal, d_bear = relative_direction(rlat_last, rlon_last, rlat, rlon)
                    main_logger.info(f"Moved {d_move:.3f}{distance_unit}, bearing of {d_bear} ({d_cardinal})")
        else:
            rlat = rlon = None
            LOCATION_IS_SET = False
            if initialize:
                main_logger.warning(
                    "Location has not been set! "
                    "This program will not be able to determine any nearby aircraft or calculate range!")
                main_logger.warning(">>> Please set location in your dump1090 configuration, then restart FlightGazer.")
            else:
                if rlat_last is not None:
                    main_logger.warning(
                        "Location positioning has been lost! Please check your dump1090 configuration!"
                    )

    except Exception as e:
        main_logger.error(f"Failed to load receiver config: {e}")

def probe_API() -> tuple[int | None, float | None]:
    """ Checks if the provided API Key is valid, and if it is, pulls stats from the last 30 days.
    This specific query doesn't use API credits according to the API reference. It does however increment
    the call amount. Returns a tuple: (api_calls, api_cost). If the call fails, returns None. """
    global runtime_sizes
    if API_KEY is None or not API_KEY: return None, None
    if NOFILTER_MODE: return None, None
    if (
        ENHANCED_READOUT
        and ENHANCED_READOUT == ENHANCED_READOUT_INIT
    ):
        return None, None
    api_calls = 0
    api_cost = 0
    date_now = datetime.datetime.now()
    time_delta_last_month = date_now - datetime.timedelta(days=30)
    date_month_iso = time_delta_last_month.astimezone().replace(microsecond=0).isoformat()
    auth_header = {'x-apikey':API_KEY, 'Accept':"application/json; charset=UTF-8"}
    base_url = API_URL + "account/usage"
    params = {'start': date_month_iso}
    try:
        response = api_session.get(base_url, headers=auth_header, params=params, timeout=10)
        response.raise_for_status()
        if response.status_code == 200:
            response_json = response.json()
            api_calls: int = response_json['total_calls']
            api_cost: float = response_json['total_cost']
            runtime_sizes[2] += len(response.content)
            return api_calls, api_cost
        else:
            main_logger.warning(f"API call failed. Status code: {response.status_code}")
            return None, None
    except KeyError:
        main_logger.warning("API returned a response that cannot be parsed.")
        return None, None
    except Exception as e:
        main_logger.warning(f"API call failed. Reason: {e}")
        return None, None

def configuration_check() -> None:
    """ Configuration checker and runtime adjustments. Actually very important.
    Only should be run once. """
    global RANGE, HEIGHT_LIMIT, FLYBY_STATS_ENABLED, FLYBY_STALENESS, LOCATION_TIMEOUT, FOLLOW_THIS_AIRCRAFT
    global BRIGHTNESS, BRIGHTNESS_2, ACTIVE_PLANE_DISPLAY_BRIGHTNESS
    global CLOCK_CENTER_ROW, CLOCK_CENTER_ENABLED, CLOCK_CENTER_ROW_2ROWS
    global LED_PWM_BITS, ADV_LED_RGB_SEQUENCE, SCROLLING_SPEED
    global UNITS_WX, OPENWEATHER_API_KEY
    global IGNORE_AIRCRAFT_ICAOS, CUSTOM_DUMP1090_LOCATION, CUSTOM_DUMP978_LOCATION
    global database_lookup_cache, focus_plane_api_results, plane_latch_times

    def switchtime_calc(num: float) -> tuple[int]:
        """ Given an input site radius, outputs a tuple
        of switch times for 2, 3, 4+ planes, in seconds. """
        minimum = 15
        maximum = 30
        mid_low_limit = 20
        low_cutoff = 2
        high_cutoff = 20
        # basic linear stuff
        short_time_slope = (maximum - minimum) / (high_cutoff - low_cutoff)
        short_time_b = maximum - (short_time_slope * high_cutoff)
        mid_time_slope = (maximum - mid_low_limit) / (high_cutoff - low_cutoff)
        mid_time_b = maximum - (mid_time_slope * high_cutoff)
        if num <= low_cutoff:
            return maximum, mid_low_limit, minimum
        elif num >= high_cutoff:
            return maximum, maximum, maximum
        else:
            short_time = int(short_time_slope * num + short_time_b)
            mid_time = int(mid_time_slope * num + mid_time_b)
            if short_time < minimum:
                short_time = minimum
            elif short_time > maximum:
                short_time = maximum
            if mid_time < minimum:
                mid_time = minimum
            elif mid_time > maximum:
                mid_time = maximum
            return maximum, mid_time, short_time

    main_logger.info("Checking settings configuration...")

    # handle case a user ignores the directions to not include the trailing slash
    if (CUSTOM_DUMP1090_LOCATION or '').endswith('/'):
        CUSTOM_DUMP1090_LOCATION = CUSTOM_DUMP1090_LOCATION[:-1]
    if (CUSTOM_DUMP978_LOCATION or '').endswith('/'):
        CUSTOM_DUMP978_LOCATION = CUSTOM_DUMP978_LOCATION[:-1]

    if not NODISPLAY_MODE:
        if not CLOCK_CENTER_ROW_CYCLE:
            try:
                if len(CLOCK_CENTER_ROW) != 2:
                    raise KeyError
                for key in CLOCK_CENTER_ROW:
                    match CLOCK_CENTER_ROW[key]:
                        case 0 | None:
                            main_logger.info(f"{key} for Clock center readout is disabled.")
                            CLOCK_CENTER_ROW[key] = None # make it simple for us down the line
                        case 1:
                            main_logger.info(f"{key} for Clock center will display Sunrise/Sunset times.")
                        case 2:
                            main_logger.info(f"{key} for Clock center will display Receiver Stats.")
                        case 3:
                            main_logger.info(f"{key} for Clock center will display extended calendar info.")
                        case 4:
                            main_logger.info(f"{key} for Clock center will display current weather info.")
                        case 5:
                            main_logger.info(f"{key} for Clock center will display extended weather info.")
                        case 6:
                            main_logger.info(f"{key} for Clock center will display range statistics.")
                        case _:
                            main_logger.warning(f"{key} for Clock center has an invalid setting. Nothing will be displayed.")
                            CLOCK_CENTER_ROW[key] = None
            except KeyError:
                main_logger.warning("Clock center readout is not properly configured.")
                CLOCK_CENTER_ROW = default_settings['CLOCK_CENTER_ROW']

            if CLOCK_CENTER_ROW['ROW1'] is None and CLOCK_CENTER_ROW['ROW2'] is None:
                CLOCK_CENTER_ENABLED = False
                main_logger.info("Clock center readout is disabled.")
            else:
                CLOCK_CENTER_ENABLED = True

            if CLOCK_CENTER_ROW["ROW2"]:
                main_logger.info("Clock center readout has two rows enabled, using smaller font size.")
                CLOCK_CENTER_ROW_2ROWS = True

            if CLOCK_CENTER_ENABLED and (
                CLOCK_CENTER_ROW["ROW1"] == CLOCK_CENTER_ROW["ROW2"]
            ):
                main_logger.warning("Clock center readout options are the same. Reverting to only one row.")
                CLOCK_CENTER_ROW_2ROWS = False
                CLOCK_CENTER_ROW['ROW2'] = None
        else:
            main_logger.info("CLOCK_CENTER_ROW_CYCLE enabled, center readout will cycle through all available options.")
            CLOCK_CENTER_ENABLED = True
            CLOCK_CENTER_ROW_2ROWS = False
            CLOCK_CENTER_ROW['ROW1'] = 1
            CLOCK_CENTER_ROW['ROW2'] = None

        if (
            LED_PWM_BITS is None
            or not isinstance(LED_PWM_BITS, int)
            or not (2 <= LED_PWM_BITS <= 11)
        ):
            main_logger.warning("LED_PWM_BITS is out of bounds or not an integer.")
            main_logger.info(f">>> Setting to default ({default_settings['LED_PWM_BITS']})")
            LED_PWM_BITS = default_settings['LED_PWM_BITS']

        match PANEL_COLOR_ORDER:
            case 1:
                ADV_LED_RGB_SEQUENCE = 'RBG'
            case 2:
                ADV_LED_RGB_SEQUENCE = 'BGR'
            case 3:
                ADV_LED_RGB_SEQUENCE = 'BRG'
            case 4:
                ADV_LED_RGB_SEQUENCE = 'GBR'
            case 5:
                ADV_LED_RGB_SEQUENCE = 'GRB'
            case _:
                ADV_LED_RGB_SEQUENCE = 'RGB'
        if ADV_LED_RGB_SEQUENCE != 'RGB':
            main_logger.info(f"Using display color order of \'{ADV_LED_RGB_SEQUENCE}\'.")

        if DISPLAY_ROTATE:
            main_logger.info("Display is rotated 180 degrees.")

        if (
            SCROLLING_SPEED is None
            or not isinstance(SCROLLING_SPEED, int)
            or not (10 <= SCROLLING_SPEED <= 50)
        ):
            main_logger.warning("SCROLLING_SPEED is out of bounds or not an integer.")
            main_logger.info(f">>> Setting to default ({default_settings['SCROLLING_SPEED']})")
            SCROLLING_SPEED = default_settings['SCROLLING_SPEED']
        else:
            if (
                JOURNEY_PLUS
                or ENHANCED_READOUT
                or ENHANCED_READOUT_AS_FALLBACK
            ) and SHOW_EVEN_MORE_INFO:
                if VERBOSE_MODE or SCROLLING_SPEED != default_settings['SCROLLING_SPEED']:
                    main_logger.info(f"Scrolling speed is set to {SCROLLING_SPEED}")

    if not NOFILTER_MODE:
        if not isinstance(RANGE, (int, float)):
            main_logger.warning("RANGE is not a number. Setting to default value "
                                f"({default_settings['RANGE'] * distance_multiplier:.2f}{distance_unit}).")
            globals()['RANGE'] = round(default_settings['RANGE'] * distance_multiplier, 2)
        if not isinstance(HEIGHT_LIMIT, int):
            main_logger.warning("HEIGHT_LIMIT is not an integer. Setting to default value "
                                f"({default_settings['HEIGHT_LIMIT'] * altitude_multiplier}{altitude_unit}).")
            globals()['HEIGHT_LIMIT'] = round(default_settings['HEIGHT_LIMIT'] * altitude_multiplier, 2)

        if not isinstance(LOCATION_TIMEOUT, int) or (15 < LOCATION_TIMEOUT > 60):
            main_logger.warning("LOCATION TIMEOUT is out of bounds or not an integer.")
            main_logger.info(f">>> Setting to default ({default_settings['LOCATION_TIMEOUT']})")
            LOCATION_TIMEOUT = default_settings['LOCATION_TIMEOUT']
        else:
            if LOCATION_TIMEOUT == 60:
                main_logger.info("Location timeout set to 60 seconds. This will match dump1090's behavior.")
            else:
                main_logger.info(f"Location timeout set to {LOCATION_TIMEOUT} seconds.")

        # set hard limits for range
        if RANGE > (20 * distance_multiplier):
            main_logger.warning(f"Desired range ({RANGE}{distance_unit}) is out of bounds. "
                                f"Limiting to {20 * distance_multiplier:.2f}{distance_unit}.")
            main_logger.info(">>> If you would like to see more aircraft, consider \'No Filter\' mode. Use or set the \'-f\' flag at startup.")
            RANGE = round(20 * distance_multiplier, 2)
        elif RANGE < (0.5 * distance_multiplier):
            main_logger.warning(f"Desired range ({RANGE}{distance_unit}) is too low. "
                                f"Limiting to {0.5 * distance_multiplier:.2f}{distance_unit}.")
            RANGE = round(0.5 * distance_multiplier, 2)

        height_warning = f"Warning: Desired height cutoff ({HEIGHT_LIMIT}{altitude_unit}) is"
        if HEIGHT_LIMIT >= (275000 * altitude_multiplier):
            main_logger.warning(f"{height_warning} beyond the theoretical limit for flight.")
            main_logger.info(f">>> Setting to a reasonable value: {75000 * altitude_multiplier:.2f}{altitude_unit}")
            HEIGHT_LIMIT = round(75000 * altitude_multiplier, 2)
        elif (75000 * altitude_multiplier) < HEIGHT_LIMIT < (275000 * altitude_multiplier):
            main_logger.warning(f"{height_warning} beyond typical aviation flight levels.")
            main_logger.info(f">>> Limiting to {75000 * altitude_multiplier:.2f}{altitude_unit}.")
            HEIGHT_LIMIT = round(75000 * altitude_multiplier, 2)
        elif HEIGHT_LIMIT < (2500 * altitude_multiplier):
            if HEIGHT_LIMIT <= 0:
                main_logger.warning(f"{height_warning} ground level or underground.")
                main_logger.warning("Aircraft won't be doing the thing aircraft do at that point (flying).")
            else:
                main_logger.warning(f"{height_warning} too low. Are aircraft landing on your house?")
            main_logger.info(f">>> Setting to a reasonable minimum: {2500 * altitude_multiplier:.2f}{altitude_unit}.")
            HEIGHT_LIMIT = round(2500 * altitude_multiplier, 2)
        main_logger.info(f"Filtering summary: <{RANGE:.2f}{distance_unit}, <{HEIGHT_LIMIT:.2f}{altitude_unit}.")

        normal, mid, fast = switchtime_calc(RANGE * distance_multiplier)
        plane_latch_times = [
            int(normal // LOOP_INTERVAL),
            int(mid // LOOP_INTERVAL),
            int(fast // LOOP_INTERVAL)
        ]
        main_logger.debug(f"Plane latch times (loops): {plane_latch_times}")

    else:
        RANGE = 10000
        HEIGHT_LIMIT = 275000
        LOCATION_TIMEOUT = 60

    if not isinstance(FLYBY_STALENESS, int) or (2 < FLYBY_STALENESS > 720):
        main_logger.warning("Desired flyby staleness is out of bounds.")
        main_logger.info(f">>> Setting to default ({default_settings['FLYBY_STALENESS']})")
        FLYBY_STALENESS = default_settings['FLYBY_STALENESS']
    if NOFILTER_MODE and FLYBY_STALENESS < 60:
        main_logger.info("No Filter mode enabled, flyby staleness now set to 60 minutes.")
        FLYBY_STALENESS = 60

    # adjust our caches
    if NOFILTER_MODE:
        database_lookup_cache = deque([{}] * 10000, maxlen=10000)
        main_logger.debug("Database lookup cache expanded to 10000 entries")
    if FLYBY_STALENESS > 60:
        deque_size_hr = 500 # baseline limit, ~500 queries/hr
        deque_size = int(round(FLYBY_STALENESS / 60, 1) * deque_size_hr)
        focus_plane_api_results = deque([None] * deque_size, maxlen=deque_size)
        main_logger.debug(f"API results cache sized to {deque_size} entries")

    if FOLLOW_THIS_AIRCRAFT:
        try:
            test1 = int(FOLLOW_THIS_AIRCRAFT, 16) # check if this produces a valid number
            if len(FOLLOW_THIS_AIRCRAFT) != 6 or test1 < 0:
                raise ValueError
            FOLLOW_THIS_AIRCRAFT = FOLLOW_THIS_AIRCRAFT.lower() # json file has the hex IDs in lowercase
            main_logger.info(f"FOLLOW_MODE enabled: Aircraft with hex ID \'{FOLLOW_THIS_AIRCRAFT}\' "
                             "will be shown when detected by the ADS-B receiver.")
        except (ValueError, TypeError):
            main_logger.warning("FOLLOW_THIS_AIRCRAFT is not a valid hex ID.")
            main_logger.info(">>> Disabling FOLLOW_MODE.")
            FOLLOW_THIS_AIRCRAFT = ""
    else:
        FOLLOW_THIS_AIRCRAFT = ""

    if IGNORE_AIRCRAFT_ICAOS:
        ign_list = IGNORE_AIRCRAFT_ICAOS.split(",")
        ign_set = set()
        for icao_ in ign_list:
            icao_i = (icao_ or '').strip()
            if len(icao_i) != 6:
                continue
            try:
                test2 = int(icao_i, 16)
                if test2 >= 0:
                    ign_set.add(icao_i)
            except Exception:
                continue
        IGNORE_AIRCRAFT_ICAOS = ign_set
        main_logger.info(f"Successfully added {len(IGNORE_AIRCRAFT_ICAOS)} out of"
                         f" {len(ign_list)} aircraft to ignore.")
    else:
        IGNORE_AIRCRAFT_ICAOS = ''

    if not FLYBY_STATS_ENABLED:
        main_logger.info("Flyby stats will not be written.")

    brightness_list = ["BRIGHTNESS", "BRIGHTNESS_2", "ACTIVE_PLANE_DISPLAY_BRIGHTNESS"]
    for setting_entry in brightness_list:
        try:
            imported_value = globals()[f"{setting_entry}"] # get current imported setting value
            if setting_entry == "ACTIVE_PLANE_DISPLAY_BRIGHTNESS" and not imported_value:
                globals()['ACTIVE_PLANE_DISPLAY_BRIGHTNESS'] = None
                continue
            if not isinstance(imported_value, int) or (imported_value < 0 or imported_value > 100):
                main_logger.warning(f"{setting_entry} is out of bounds or not an integer.")
                main_logger.info(f">>> Using default value ({default_settings[setting_entry]}).")
                globals()[f"{setting_entry}"] = default_settings[setting_entry]
        except KeyError:
            pass

    if ALTERNATIVE_FONT:
        main_logger.info("Using the alternative font style.")

    if JOURNEY_PLUS:
        if SHOW_EVEN_MORE_INFO:
            main_logger.info("JOURNEY_PLUS and SHOW_EVEN_MORE_INFO enabled, behold peak FlightGazer form!")
        else:
            main_logger.info("JOURNEY_PLUS mode enabled, enjoy the additional info.")

    if SHOW_EVEN_MORE_INFO and EXTENDED_DETAILS:
        main_logger.info("EXTENDED_DETAILS enabled: aircraft registration, squawk, and airline telephonic callsign will be shown in the marquee.")

    if FASTER_REFRESH:
        main_logger.info("FASTER_REFRESH enabled: dump1090 polling rate is now 1 second.")

    if NO_GROUND_TRACKING and not NOFILTER_MODE:
        main_logger.info("NO_GROUND_TRACKING enabled: FlightGazer will ignore aircraft on the ground.")

    if not NO_DUMP978_SEARCH:
        main_logger.info("NO_DUMP978_SEARCH disabled: FlightGazer will search for both dump1090 and dump978.")

    if ORJSON_IMPORTED:
        main_logger.debug("orjson module imported and will be used for faster dump1090 json decoding.")

    if not WRITE_STATE:
        main_logger.info("FlightGazer will not write its state to a file.")

    if OPENWEATHER_API_KEY and not isinstance(OPENWEATHER_API_KEY, str):
        main_logger.warning("Provided OpenWeatherMap API key is not a string. Weather data will be unavailable.")
        OPENWEATHER_API_KEY = ''

    if not isinstance(UNITS_WX, int):
        main_logger.warning("UNITS_WX is invalid. Setting to default.")
        UNITS_WX = 0

    main_logger.info("Settings check complete.")

def configuration_check_api() -> None:
    """ Check the API configuration. Handles `EHNANCED_READOUT` and `ENHANCED_READOUT_INIT` as well. """
    """ Programmer's notes: Don't forget to set `API_KEY` to an empty string to disable the API as other
    parts of this program will use that to determine if the API is even available. """
    global API_KEY, API_DAILY_LIMIT, api_usage_cost_baseline, API_COST_LIMIT, API_cost_limit_reached
    global ENHANCED_READOUT, ENHANCED_READOUT_INIT
    global api_cache, API_cache_present

    # check the API config
    main_logger.info("Checking API settings...")
    if not NOFILTER_MODE:
        if not isinstance(API_KEY, str):
            main_logger.warning("API key is invalid.")
            API_KEY = ""

        if (
            API_KEY and (
                API_DAILY_LIMIT is not None
                and not isinstance(API_DAILY_LIMIT, int)
                )
        ) or (
            isinstance(API_DAILY_LIMIT, int)
            and API_DAILY_LIMIT <= 0
        ):
            main_logger.warning("API_DAILY_LIMIT is invalid. Refusing to use API to prevent accidental overcharges.")
            API_DAILY_LIMIT = None
            API_KEY = ""

        if (
            API_KEY and (
                API_COST_LIMIT is not None
                and not isinstance(API_COST_LIMIT, (float, int))
                )
        ) or (
            isinstance(API_COST_LIMIT, (float, int))
            and API_COST_LIMIT <= 0
        ):
            main_logger.warning("API_COST_LIMIT is invalid. Refusing to use API to prevent accidental overcharges.")
            API_COST_LIMIT = None
            API_KEY = ""

        if ENHANCED_READOUT:
            main_logger.info("ENHANCED_READOUT setting is enabled. API will not be used.")
            API_KEY = ""

        # test if the API key works
        if API_KEY:
            api_use = None
            api_cost = None
            api_use, api_cost = probe_API() # our biggest blocker, usually takes a few seconds

            if api_use is None:
                main_logger.error("API will not be used; provided API Key failed to return a valid response.")
                API_KEY = ""
            else:
                main_logger.info(f"API Key \'***{API_KEY[-5:]}\' is valid.")
                main_logger.info(f">>> Stats from the past 30 days: {api_use} total calls, costing ${api_cost:.3f}.")
                api_usage_cost_baseline = api_cost

        if API_KEY: # test again
            if ENHANCED_READOUT_AS_FALLBACK and DISPLAY_IS_VALID:
                main_logger.info("ENHANCED_READOUT_AS_FALLBACK is enabled. When an API limit is reached, ENHANCED_READOUT will be used.")

            if API_DAILY_LIMIT is None:
                main_logger.info("No daily limit set for API calls.")
            else:
                main_logger.info(f"Limiting API calls to {API_DAILY_LIMIT} per day.")

            if API_COST_LIMIT is None:
                main_logger.info("No cost limit set for API calls.")
            else:
                API_COST_LIMIT = round(API_COST_LIMIT, 2)
                if api_cost < API_COST_LIMIT:
                    main_logger.info(f"Limiting API calls to when usage is near ${API_COST_LIMIT:.2f}. (${(API_COST_LIMIT - api_cost):.2f} available to use)")
                else:
                    main_logger.warning(f"Current API usage (${api_cost}) exceeds set limit (${API_COST_LIMIT:.2f}).")
                    main_logger.info(">>> Disabling API until credits are available again. (checks will occur every midnight)")
                    API_cost_limit_reached = True

        if not API_KEY and DISPLAY_IS_VALID:
            if ENHANCED_READOUT:
                main_logger.info("Additional info provided by dump1090 will be substituted on display instead.")
            elif not ENHANCED_READOUT and not ENHANCED_READOUT_AS_FALLBACK:
                main_logger.info("Setting ENHANCED_READOUT or ENHANCED_READOUT_AS_FALLBACK to \'true\' is highly recommended.")
            elif not ENHANCED_READOUT and ENHANCED_READOUT_AS_FALLBACK:
                ENHANCED_READOUT = True
                main_logger.info("API not in use and ENHANCED_READOUT_AS_FALLBACK enabled, ENHANCED_READOUT is now forced to \'True\'.")
    else:
        main_logger.info("No Filter mode is enabled. API will not be used.")
        API_KEY = ""

    ENHANCED_READOUT_INIT = ENHANCED_READOUT
    api_scheduling_thread.start()

    if API_KEY and API_PERSISTENT_CACHE:
        main_logger.info("API persistent cache feature is enabled, loading features...")
        try:
            from utilities.API_db_cache import APICacheHandler
            api_cache = APICacheHandler(database_location=API_CACHE_DATABASE, timeout=LOOP_INTERVAL, stale=30)
            API_cache_present = api_cache.connect()
            if api_cache.is_connected():
                api_cache.prune()
                main_logger.info(f"Successfully connected to \'{API_CACHE_DATABASE}\'")
            else:
                main_logger.error("Could not connect to the database.")
        except ImportError:
            main_logger.warning("Failed to load required database handler. "
                                "API functionality remains unaffected, but the persistent cache is unavailable.")

    api_init_wait_event.set()

    main_logger.info("API check complete.")

def read_receiver_stats() -> None:
    """ Poll receiver stats from dump1090. Writes to `receiver_stats`.
    Needs to run on its own thread as its timing does not depend on `LOOP_INTERVAL`. """
    # inspired by https://github.com/wiedehopf/graphs1090/blob/master/dump1090.py
    if not DUMP1090_IS_AVAILABLE: return # don't start this thread if, only at startup, dump1090 is unavailable
    global receiver_stats
    global is_airspy

    # check what kind of SDR we're using before running
    airspy = False
    rtlsdr_stats = Path(URL, 'stats.json')
    airspy_stats_locations = [
        Path('/run/airspy_adsb/stats.json'),
        Path('/run/adsb-feeder-airspy/airspy_adsb/stats.json')
    ]
    airspy_stats = None
    if USING_FILESYSTEM:
        sec_count = 0
        wait_time = 5
        wait_limit = 30
        # we need to wait for the airspy service to fully warm up, especially at system start
        # we also don't want to immediately jump to reading dump1090/readsb stats if there actually is
        # an airspy on this setup as those files won't have any of the signal stats
        while sec_count <= wait_limit:
            for air_s in airspy_stats_locations:
                if air_s.is_file():
                    airspy_stats = air_s
                    airspy = True
                    is_airspy = True
                    main_logger.info(f"Detected an Airspy setup ({str(airspy_stats.absolute())[:-11]}) running on this system.")
                    break
            if airspy:
                break
            if sec_count < wait_limit:
                time.sleep(wait_time)
            sec_count += wait_time

    while True:
        if watchdog_triggers > (watchdog_setpoint - 1):
            main_logger.debug("Watchdog has been triggered too many times. Terminating thread and disabling receiver stats.")
            receiver_stats['Gain'] = None
            receiver_stats['Noise'] = None
            receiver_stats['Strong'] = None
            break
        gain_now = None
        noise_now = None
        loud_percentage = None
        if DUMP1090_IS_AVAILABLE:
            if not airspy:
                try:
                    if USING_FILESYSTEM:
                        with open(rtlsdr_stats, 'rb') as stats_file:
                            if ORJSON_IMPORTED:
                                stats = orjson.loads(stats_file.read())
                            else:
                                stats = json.load(stats_file)
                    else:
                        receiver_req = session.get(URL + '/data/stats.json', headers=USER_AGENT, timeout=5)
                        receiver_req.raise_for_status()
                        receiver_data = receiver_req.content
                        if ORJSON_IMPORTED:
                            stats = orjson.loads(receiver_data)
                        else:
                            stats = json.loads(receiver_data)

                    if 'last1min' in stats:
                        try:
                            noise_now = stats['last1min']['local']['noise']
                        except KeyError:
                            noise_now = None
                        try:
                            messages1min = stats['last1min']['messages']
                            loud_messages = stats['last1min']['local']['strong_signals']
                            if messages1min == 0:
                                loud_percentage = 0
                            else:
                                loud_percentage = round((loud_messages / messages1min) * 100, 3)
                        except KeyError:
                            loud_percentage = None
                    else:
                        noise_now = None
                        loud_percentage = None

                    if 'gain_db' in stats:
                        gain_now = stats['gain_db']
                    else:
                        gain_now = None

                except Exception:
                    pass
            else:
                try:
                    with open(airspy_stats) as stats_file:
                        if ORJSON_IMPORTED:
                            stats = orjson.loads(stats_file.read())
                        else:
                            stats = json.load(stats_file)
                    gain_now = stats['gain']
                    noise_now = stats['noise']['median']
                    loud_percentage = stats['preamble_filter']
                except Exception:
                    pass

        receiver_stats['Gain'] = gain_now
        receiver_stats['Noise'] = noise_now
        receiver_stats['Strong'] = loud_percentage
        if not airspy:
            time.sleep(10) # don't need to poll too often
        else:
            time.sleep(60) # airspy stats only updates once a minute

def suntimes() -> None:
    """ Update sunrise and sunset times """
    global sunset_sunrise
    if LOCATION_IS_SET:
        sun = Sun(rlat, rlon)
        time_now = datetime.datetime.now().astimezone()
        try:
            sunset_sunrise['Sunrise'] = sun.get_sunrise_time(time_now).astimezone()
            sunset_sunrise['Sunset'] = sun.get_sunset_time(time_now).astimezone()
            if sunset_sunrise['Sunset'] < sunset_sunrise['Sunrise']:
                main_logger.debug("suntimes bug present, correcting sunset time.")
                sunset_sunrise['Sunset'] += datetime.timedelta(days=1)
        except SunTimeException:
            sunset_sunrise['Sunrise'] = None
            sunset_sunrise['Sunset'] = None
    else:
        sunset_sunrise['Sunrise'] = None
        sunset_sunrise['Sunset'] = None
    main_logger.debug(f"Sunrise: {sunset_sunrise['Sunrise']}, Sunset: {sunset_sunrise['Sunset']}")

def timesentinel() -> None:
    """ Thread that watches for time changes (eg: system time changes after a reboot, DST, etc).
    Also serves as a "canary in the coal mine" for systems that are thrashing significantly. """
    while True:
        time_now = datetime.datetime.now()
        time.sleep(1)
        timechange = (datetime.datetime.now() - time_now).total_seconds() - 1
        if abs(timechange) > 2:
            main_logger.info(f"Time has been changed by {timechange:.1f} seconds. (was {time_now})")

def perf_monitoring() -> None:
    """ Monitor average CPU and memory usage for this process as a separate polling thread. """
    global resource_usage

    def get_cpu_temp_sensor() -> str | None:
        """ Determines what CPU temp sensor (if available) is present.
        Modified from my other project, UNRAID Status Screen. """

        if not hasattr(psutil, "sensors_temperatures"):
            return None
        else:
            # check if there are any temperature sensors on the system
            temps_test = psutil.sensors_temperatures()
            if not temps_test:
                return None

        # probe possible temperature names
        # generic names, then Intel, then AMD
        probe_sensor_names = [
            'cpu_thermal',
            'cpu_thermal_zone',
            'coretemp',
            'k10temp',
            'k8temp',
        ]
        # try until we hit our first success
        for sensor_entry in probe_sensor_names:
            if not sensor_entry:
                continue
            try:
                _ = psutil.sensors_temperatures()[sensor_entry][0].current
                return sensor_entry
            except Exception:
                continue
        return None

    cpu_temp_sensor = get_cpu_temp_sensor()
    if cpu_temp_sensor is not None:
        main_logger.debug(f"CPU temperature sensor: {cpu_temp_sensor}")
    else:
        main_logger.debug("No CPU temperature sensor found or temp readout not supported on this system.")
    if this_process:
        while True:
            if cpu_temp_sensor is not None:
                cpu_temp = psutil.sensors_temperatures()[cpu_temp_sensor][0].current
            else:
                cpu_temp = None
            with this_process.oneshot():
                current_memory_usage = round(this_process.memory_info().rss / 1048576, 3)
                this_process_cpu = this_process.cpu_percent(interval=None) / CORE_COUNT
            resource_usage[0] = this_process_cpu
            resource_usage[1] = current_memory_usage
            resource_usage[2] = cpu_temp
            time.sleep(5)

def aircraft_db_checker() -> None:
    """ Function that checks the aircraft database periodically
    (assumed to be run from the scheduler) """
    global database_ver, database_stats, database_lookup_cache
    if DATABASE_CONNECTED:
        _ = db.connect()
        old_db_ver = database_ver
        database_ver = db.database_version
        if database_ver != old_db_ver:
            database_stats[0] = db.queries
            database_stats[1] = db.query_misses
            database_stats[2] = db.query_errors
            database_stats[3] = db.average_speed
            database_stats[4] = db.last_access_speed
            # totally not confusing in any way
            database_lookup_cache.clear()
            database_lookup.cache_clear()

# =========== Program Setup III ============
# ===========( Core Functions )=============
""" ----- Thread Signaling Layout -----

░░░ main_loop_generator() ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░
░       loop()                                                                              ░
░         ├- -<- - - -<- - - -<- - - -<- - - -<- - - -<- - - -<- - - ┐                      ░
░         ├───► dump1090_hearbeat() ► dump1090_loop() ► ─┐           ▲ (transient event)    ░
░         └───< sleep for LOOP_INTERVAL <────<─┬──<────◄─┴─► Exception Handling             ░
░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ | ░░░░░░░░░           ▼ (if too many errors) ░
            ┌────────────────┬──────────────┬──┘         ░           |                      ░
            ▼                ▼              ▼            ░░░░░░░░░░░ ▼ ░░░░░░░░░░░░░░░░░░░░░░
    [AirplaneParser]   [synchronizer]   [DistantDeterminator]      [dump1090Watchdog]
            |
            ├────────────────┬──────────────────┐
            ▼                ▼                  ▼
      [APIFetcher]1   [DisplayFeeder]2   [PrintToConsole]3
      6▲ 5▲ ▲                |4                 ▼
       |  | └- - - - - - - - ┘             [WriteState]
       |  |
       |  └ - - - - - -  extract_API_results()
       └ - - - - - - - API_Scheduler()

1 = Only executes completely when the following are true:
    - API_KEY exists                 | set only on startup
    - NOFILTER_MODE is False         | set only on startup
    - api_limiter_reached() is False | can change during runtime
    - ENHANCED_READOUT is False      | can change during runtime

2 = Always runs, unless: NODISPLAY_MODE is True or DISPLAY_IS_VALID is False
    - NODISPLAY_MODE   | set only on startup
    - DISPLAY_IS_VALID | can change during runtime

3 = Only executes completely when INTERACTIVE is True, always sends a signal
    to WriteState

4 = If ENHANCED_READOUT_AS_FALLBACK is True, there exists a Condition
    so that APIFetcher can wait until DisplayFeeder is done and evaluate
    the value of ENHANCED_READOUT

5 = If extract_API_results() encounters a stale result, it will trigger
    the API fetcher outside of the normal signaling path. This occurs
    when the API result expires while the focus plane is selected and there
    are no other planes in the area to naturally cause AirplaneParser to
    initiate the normal work chain. In this case, only DisplayFeeder is able to
    use extract_API_results() with the trigger flag. Additional note:
    when the normal signal chain is traversed with a stale entry in the results deque,
    the API fetcher will handle the signal from AirplaneParser first, then
    the calls from extract_API_results() will follow, as long as `api_results_waiting`
    is False.

6 = API_Scheduler() will trigger an API call if `focus_plane` is present and the thread
    switches API access "on" when it was previously "off"

"""

def runtime_accumulators_reset() -> None:
    """ Resets `unique_planes_seen` and other daily accumulators.
    Also is responsible to the API cost polling. (this function is scheduled to run at midnight) """
    date_now_str = (datetime.datetime.now() - datetime.timedelta(seconds=10)).strftime('%Y-%m-%d')
    global unique_planes_seen, selection_events, FOLLOW_THIS_AIRCRAFT_SPOTTED, high_priority_events
    global api_hits, API_daily_limit_reached, api_usage_cost_baseline, estimated_api_cost, API_cost_limit_reached
    global really_active_adsb_site, really_really_active_adsb_site, achievement_time, super_far_plane
    global algorithm_daily_runtime, dump1090_failures, determination_symphony, unique_distant_planes, general_stats
    total_plane_count = len(unique_planes_seen)
    timestamp = time.monotonic()

    daily_stats_str = []
    daily_stats_str_2 = []
    algorithm_time = strfdelta(algorithm_daily_runtime, fmt='{H:02}:{M:02}:{S:02}', inputtype='s')
    stats_unavailable = ''
    if total_plane_count == 0: # "why is it zero?"
        if not DUMP1090_IS_AVAILABLE: # "okay, something's wrong"
            if (
                watchdog_triggers >= watchdog_setpoint
                or not LOCATION_IS_SET
            ): # we terminated the connection to dump1090 or the connection didn't exist in the first place
                stats_unavailable = f"> Daily stats are unavailable as there is no connection to {dump1090}."
        else:
            if not LOCATION_IS_SET and not NOFILTER_MODE:
                stats_unavailable = "> Daily stats are unavailable as site location is not set."
            elif NOFILTER_MODE and timestamp - START_TIME > 10800: # guard against when runtime isn't long enough
                stats_unavailable = ("> Daily stats are unavailable as no aircraft were detected. "
                                    "(There might be something wrong with the site setup)")

    if stats_unavailable:
            main_logger.warning(stats_unavailable)
            main_logger.info(">>> Please fix the underlying issue and restart FlightGazer.")
    else:
        if NOFILTER_MODE:
            d_txt = "flights observed"
        else:
            d_txt = "flybys"
        daily_stats_str.append(f"> DAILY STATS for {date_now_str}: {total_plane_count} {d_txt}.")
        if not NOFILTER_MODE:
            daily_stats_str.append(f" Time that there were aircraft in the area: {algorithm_time}")
            if (timestamp - START_TIME) >= 86400:
                daily_stats_str.append(f" ({(algorithm_daily_runtime / 86400) * 100:.1f}% of the day)")
            else:
                daily_stats_str.append(" (from program start)")
        main_logger.info(f"{''.join(daily_stats_str)}")
        if not NOFILTER_MODE:
            daily_stats_str_2.append("Events:")
            if high_priority_events > 0:
                daily_stats_str_2.append(f" {high_priority_events} high-priority overrides occurred.")
            daily_stats_str_2.append(f" {selection_events} aircraft selections.")
            daily_stats_str_2.append(f" Farthest distance detected: {general_stats['Max']} {distance_unit}.")
            main_logger.info(f"{''.join(daily_stats_str_2)}")

    if (
        (
            selection_events >= 1000
            or (
                total_plane_count >= 700
                and not NOFILTER_MODE
            )
            or (algorithm_daily_runtime > 36000) # 10 hours
        )
        and not really_active_adsb_site
    ):
        main_logger.info("This appears to be a rather active ADS-B site. "
                         "Very nice setup you have here, hopefully you're sharing your data!")
        really_active_adsb_site = True

    if (
        total_plane_count >= 1250
        and not NOFILTER_MODE
        and (
            RANGE <= (2 * distance_multiplier)
            and HEIGHT_LIMIT <= (15000 * altitude_multiplier)
        )
        and FLYBY_STALENESS >= 30
        and (timestamp - START_TIME) > 72000
    ): # little easter egg only very few will see in the logs (if you're reading this from the source then lmao)
        if not really_really_active_adsb_site:
            achievement_time = date_now_str
        really_really_active_adsb_site = True
        congrats = [
            "Actually, wow, this is a really, REALLY active site. Do you live in front of multiple runways or something?",
            "in a day is crazy. How are the property values looking like over there?",
            "I bet you don't even hear all those planes anymore at this point. Heard ATC need some staff...",
            "in a day is wild. Is there a holiday coming up or something?",
            "full respect for your local controllers. Managing all those planes is serious work.",
            "your local major airport probably just hates your location today. Good numbers though.",
            "They say that \"steel jets can't melt beam fuel\" or \"beam melts can't fuel steel jets\" or however that meme goes.",
            "the winds have decided your fate: become one with an approach lighting system.",
            "do you like planes?????",
        ]
        main_logger.info(f"{total_plane_count} flybys... {congrats[random.randint(0, len(congrats) - 1)]}")

    if really_really_active_adsb_site and 0 < total_plane_count <= 300:
        # opposite direction of congrats (https://i.kym-cdn.com/photos/images/original/002/573/423/ced.jpg)
        mythical = [
            "Quiet day, huh?",
            "There are places quieter than here, crazy to think.",
            "The airports gave you a break this time. Hope you enjoyed the day.",
            "Serenity and sonorous silence -- stillness suffuses the sky as the machines of air slumber.",
            "Hopefully this isn't affecting your rankings on some leaderboards (if you're into that).",
            "What happened to all the planes???",
        ]
        main_logger.info(f"{total_plane_count} flybys... {mythical[random.randint(0, len(mythical) - 1)]}")

    if super_far_plane and not combined_feed:
        dxing_log()

    if sum(api_hits) > 0: # if we used the API at all
        main_logger.info(
            f"API STATS for {date_now_str}: {api_hits[0] + api_hits[2]}/"
            f"{api_hits[0] + api_hits[1] + api_hits[2]} "
            f"successful API calls, of which {api_hits[2]} returned no data. "
            f"Estimated cost: ${estimated_api_cost:.2f}"
        )

    # do the actual reset
    unique_planes_seen.clear()
    for i in range(len(api_hits)):
        api_hits[i] = 0
    if API_daily_limit_reached:
        API_daily_limit_reached = False
        main_logger.debug("API calls for the day have been reset.")
    selection_events = 0
    high_priority_events = 0
    algorithm_daily_runtime = 0
    super_far_plane.clear()
    # reset the distance tracker for `DistantDeterminator`
    dispatcher.send(message='', signal=MIDNIGHT_RESET, sender=runtime_accumulators_reset)
    unique_distant_planes.clear()
    general_stats['Max'] = 0.
    if FOLLOW_THIS_AIRCRAFT_SPOTTED:
        FOLLOW_THIS_AIRCRAFT_SPOTTED = False
    if dump1090_failures > 0 and watchdog_triggers == 0:
        dump1090_failures -= 1
        main_logger.info(f"Lowering timeout count by 1 (now at {dump1090_failures}).")

    if API_cache_present:
        api_cache.prune()
        api_db_performance[5] = api_cache.commits

    # update current API usage to what's reported on FlightAware's side
    if API_KEY:
        api_calls, api_cost = probe_API()
        # this is our internal cost tracking
        api_usage_cost_sofar = api_usage_cost_baseline + estimated_api_cost
        if api_cost is not None:
            main_logger.info(f"Queried API, actual usage is ${api_cost:.2f}, with {api_calls} total calls over the past 30 days.")
            # NB: the 'ground truth' for API usage returned by the API itself is not realtime and lags by almost 15 minutes.
            # Thus, it's expected that when doing this call, the API will under report the actual usage.
            # We update the baseline with the delta of what we estimated so far in the day and what the API says we used (which should be more accurate)
            if api_usage_cost_sofar > api_cost:
                cost_delta = api_usage_cost_sofar - api_cost
            else: # we under-estimated, the API has the correct number here
                cost_delta = 0.
            # check the API result cache for the last time we made an API call
            safe_to_use_API_cost = False
            try:
                last_result_time = focus_plane_api_results[-1]['APIAccessed']
                if (timestamp - last_result_time) > (15 * 60): # the last API call happened more than 15 minutes ago
                    safe_to_use_API_cost = True
                    cost_delta = 0
                else:
                    if cost_delta > 0.1: cost_delta = 0.1 # limit how far off we are in our internal running calculations over time
            except Exception:
                last_result_time = None
                if cost_delta > 0.1: cost_delta = 0.1
            api_usage_cost_baseline = api_cost + cost_delta # keep a buffer that makes hitting the cost limit faster based on what the API returned
            main_logger.info(f"Difference between calculated (${api_usage_cost_sofar:.3f}) "
                             f"and actual cost: ${abs(api_usage_cost_sofar - api_cost):.3f}")
            if API_COST_LIMIT is not None:
                estimated_api_cost = 0.
                if api_cost < API_COST_LIMIT:
                    main_logger.info(f"${API_COST_LIMIT - api_cost:.2f} of API credit "
                                     f"remains before reaching cost limit (${API_COST_LIMIT:.2f}).")
                    if API_cost_limit_reached:
                        main_logger.info("There are credits available again, API will be re-enabled.")
                        # from real-world testing, the cost limit is usually reached many hours before the midnight API check
                        # (we still check though)
                        if safe_to_use_API_cost:
                            api_usage_cost_baseline = api_cost
                        else:
                            api_usage_cost_baseline = api_cost + cost_delta
                        API_cost_limit_reached = False
                else:
                    main_logger.warning(f"API usage currently exceeds the set cost limit (${API_COST_LIMIT:.2f}).")
                    if not API_cost_limit_reached:
                        API_cost_limit_reached = True
        else: # don't reset/adjust the counters
            main_logger.warning("Unable to query API usage, will try again in 24 hours.")
            if API_COST_LIMIT is not None:
                main_logger.info(f">>> Running on the assumption that ${API_COST_LIMIT - api_usage_cost_sofar:.2f} of credit remains.")
                api_usage_cost_baseline = api_usage_cost_sofar
                estimated_api_cost = 0.

def flyby_stats() -> None:
    """ If `FLYBY_STATS_ENABLED` is true, write the gathered stats from our flybys to a csv file.
    When this is run for the first time, it will check if `FLYBY_STATS_FILE` exists and sets appropriate flags.
    If `FLYBY_STATS_FILE` is valid, subsequent calls to this function will append data to the end of it.
    This function assumes it will be called hourly to keep track of stats thoughout the day.
    Written values are accumulative and are reset at midnight. """
    global flyby_stats_present, FLYBY_STATS_ENABLED
    if not FLYBY_STATS_ENABLED:
        return
    header = "Date,Number of flybys,API calls (successful),API calls (failed),API calls (empty)\n"
    if FLYBY_STATS_FILE.is_file() and not flyby_stats_present:
        with open(FLYBY_STATS_FILE, 'r') as stats: # check if the file has a valid header
            head = next(stats)
            if head == header:
                flyby_stats_present = True
                main_logger.info(f"Flyby stats file \'{FLYBY_STATS_FILE}\' is present.")
            else:
                main_logger.warning(f"Header in \'{FLYBY_STATS_FILE}\' is incorrect or has been modified. Stats will not be saved.")
                FLYBY_STATS_ENABLED = False

        # load in last line of stats file, check if today's the current date, and re-populate our running stats
        if flyby_stats_present:
            # https://stackoverflow.com/a/54278929
            with open(FLYBY_STATS_FILE, 'rb') as f:
                try:
                    f.seek(-2, os.SEEK_END)
                    while f.read(1) != b'\n':
                        f.seek(-2, os.SEEK_CUR)
                except OSError: # handle the case of a one line file
                    f.seek(0)
                last_line = f.readline().decode()
            if not last_line.strip():
                main_logger.warning("Could not load last line from flyby stats file as it is empty. Assuming clean stats.")
                return
            date_now_str = datetime.datetime.now().strftime('%Y-%m-%d')
            last_line_split = last_line.split(",")
            last_date = (last_line_split[0]).split(" ")[0] # splitting strftime('%Y-%m-%d %H:%M')
            if date_now_str == last_date:
                global api_hits, unique_planes_seen, estimated_api_cost
                try:
                    planes_seen = int(last_line_split[1])
                    api_hits[0] = int(last_line_split[2])
                    api_hits[1] = int(last_line_split[3])
                    api_hits[2] = int(last_line_split[4])
                except Exception:
                    main_logger.error("Data from flyby stats file is malformed and could not be loaded.")
                    return
                estimated_api_cost = API_COST_PER_CALL * (api_hits[0] + api_hits[2])
                for i in range(planes_seen):
                    # fill the set with filler values, we don't recall the last contents of `unique_planes_seen`
                    unique_planes_seen.append(
                        {
                            "ID": i+1,
                            "Time": time.monotonic(),
                            "Flyby": len(unique_planes_seen) + 1
                        }
                    )
                main_logger.info(f"Successfully reloaded last written data for {date_now_str}. "
                                 f"Flybys: {planes_seen}. API calls: {api_hits[0] + api_hits[2]}")
        return

    elif not FLYBY_STATS_FILE.is_file():
        try:
            Path(FLYBY_STATS_FILE).touch(mode=0o777)
            with open(FLYBY_STATS_FILE, 'w') as stats:
                stats.write(header)
            main_logger.info(f"No Flyby stats file was found. A new flyby stats file \'{FLYBY_STATS_FILE}\' was created.")
            flyby_stats_present = True
            return
        except Exception:
            main_logger.error(f"Cannot write to \'{FLYBY_STATS_FILE}\'. Stats will not be saved.")
            FLYBY_STATS_ENABLED = False
            return

    if flyby_stats_present:
        date_now_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
        try:
            with open(FLYBY_STATS_FILE, 'a') as stats:
                stats.write(f"{date_now_str},{len(unique_planes_seen)},{api_hits[0]},{api_hits[1]},{api_hits[2]}\n")
                stats.flush()
                os.fsync(stats.fileno())
        except Exception:
            main_logger.error(f"Cannot write to \'{FLYBY_STATS_FILE}\'. Data for {date_now_str} has been lost.")

class PrintToConsole:
    """ Our print-to-console routine when Interactive mode is enabled (should be most of the time) """

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        register_signal_handler(self.loop, self.print_to_console, signal=PLANE_SELECTOR_DONE, sender=AirplaneParser.plane_selector)
        register_signal_handler(self.loop, self.end_thread, signal=END_THREADS, sender=sigterm_handler)
        if INTERACTIVE:
            sys.stdout.reconfigure(line_buffering=True)
        main_logger.debug(f"Text output is buffered: {isinstance(sys.stdout.buffer, BufferedWriter)}")
        self.run_loop()

    def print_to_console(self, message) -> None:
        """ Do the printing """
        if not INTERACTIVE:
            # trigger `WriteState`
            dispatcher.send(message='', signal=LOOP_WORK_COMPLETE, sender=PrintToConsole.print_to_console)
            return
        global process_time2
        print_time_start = time.perf_counter()
        plane_count = len(relevant_planes)
        reference_time = time.monotonic()
        run_time = reference_time - START_TIME
        time_print = f"{datetime.datetime.now()}".split(".")[0]
        ver_str = VERSION.split(" --- ")[0]

        rst = "\x1b[0m"
        fade = "\x1b[2m"
        italic = "\x1b[3m"
        white_highlight = "\x1b[0;30;47m"
        red_warning = "\x1b[0;30;41m"
        yellow_warning = "\x1b[0;30;43m"
        green_highlight = "\x1b[0;30;42m"
        blue_highlight = "\x1b[0;37;44m"
        yellow_text = "\x1b[0;33m"

        cls()
        # header section
        print(f"{rst}{green_highlight}===== FlightGazer {ver_str} Console Output ====={rst} "
              f"{fade}Time now: {time_print} | Runtime: {timedelta_clean(run_time)}{rst}")
        if really_really_active_adsb_site:
            print(f"{fade}Achievement Unlocked! ({achievement_time}) --- {rst}"
                  f"////// {italic}I heard you like planes.{rst} \\\\\\\\\\\\{fade} (Have >1250 flybys in a day)")
        if not DUMP1090_IS_AVAILABLE:
            if watchdog_triggers == 0:
                print(f"{red_warning}********** dump1090 did not successfully load. "
                      f"There will be no data! **********{rst}\n")
                print(f"{white_highlight}Please check your settings, your network connection, "
                      f"and the status of dump1090. Then, restart FlightGazer.{rst}")
            elif watchdog_triggers > 0 and watchdog_triggers < watchdog_setpoint:
                print(f"{yellow_warning}***** Watchdog triggered. "
                      f"There is currently a pause on {dump1090} processing. *****{rst}\n")
            elif watchdog_triggers >= watchdog_setpoint:
                print(f"{red_warning}***** {dump1090} connection is too unstable! "
                      f"No more data will be processed! *****{rst}")
                print(f"         {white_highlight}Please correct the underlying issue then restart FlightGazer.{rst}\n")

        if DUMP1090_IS_AVAILABLE and not LOCATION_IS_SET and not NOFILTER_MODE:
            print(f"{yellow_warning}********** Location is not set! "
                  f"No aircraft information will be shown! **********{rst}\n")

        display_unavailable_str = ""
        if not DISPLAY_IS_VALID and not NODISPLAY_MODE:
            display_unavailable_str = f"{red_warning}**********       Display output is unavailable.     **********{rst}"
            print(display_unavailable_str)
        elif NODISPLAY_MODE:
            print(f"{white_highlight}**********      Console-only mode      **********{rst}")

        # filters status
        filt_algo_str = []
        filter_stat_str_1 = ""
        if DUMP1090_IS_AVAILABLE:
            if not NOFILTER_MODE:
                filt_algo_str.append(f"{fade}Filters enabled: <{RANGE}{distance_unit}, <{HEIGHT_LIMIT}{altitude_unit}")
                if FOLLOW_THIS_AIRCRAFT:
                    filt_algo_str.append(f", + \'{FOLLOW_THIS_AIRCRAFT}\'")
                if IGNORE_AIRCRAFT_ICAOS:
                    filt_algo_str.append(f", ignoring {len(IGNORE_AIRCRAFT_ICAOS)} aircraft")
                active_time = strfdelta(algorithm_daily_runtime, fmt='{H:02}:{M:02}:{S:02}', inputtype='s')
                filt_algo_str.append(f" | Active time today: {active_time}")
                if VERBOSE_MODE:
                    filt_algo_str.append(" | Verbose Mode")
                filt_algo_str.append(f"{rst}")
                print("".join(filt_algo_str))
            else:
                if DUMP978_JSON is None:
                    filter_stat_str_1 = (f"{white_highlight}******* No Filter mode enabled. "
                                         f"All aircraft with locations detected by {dump1090} shown. *******{rst}\n")
                    print(filter_stat_str_1)
                else:
                    filter_stat_str_1 = (f"{white_highlight}******* No Filter mode enabled. "
                                         f"All aircraft with locations detected by {dump1090} and dump978 shown. *******{rst}\n")
                    print(filter_stat_str_1)
        if range_too_large:
            filter_stat_str_1 = (f"{yellow_warning}***** Aircraft activity is too high. "
                                 f"Consider lowering RANGE and HEIGHT_LIMIT *****{rst}")
            print(filter_stat_str_1)
        if combined_feed:
            print(f"{yellow_warning}***** FlightGazer is only meant for single sites. "
                  f"This might be a combined feed. *****{rst}\n")

        if focus_plane_iter != 0:

            next_select = focus_plane_iter + (focus_plane_TTL - focus_plane_infocus)
            # algorithm state
            algo_header = []
            if plane_count == 1 and not selection_override:
                algo_header.append(f"{fade}[Inside focus loop {focus_plane_iter}]")
                if VERBOSE_MODE:
                    algo_header.append(f" | TTL values: {focus_plane_infocus}, {focus_plane_TTL}\n")
                else:
                    algo_header.append(f"{rst}\n")
                print(''.join(algo_header))
            elif selection_override and plane_count > 0:
                algo_header.append(
                    f"{fade}[Inside focus loop {focus_plane_iter}, watching: "
                    f"{yellow_warning}\'{focus_plane}\'{rst} (High priority){fade}]"
                )
                if VERBOSE_MODE:
                    algo_header.append(f" | TTL values: {focus_plane_infocus}, {focus_plane_TTL}\n")
                else:
                    algo_header.append(f"{rst}\n")
                print(''.join(algo_header))
            else:
                algo_header.append(
                    f"{fade}[Inside focus loop {focus_plane_iter}, next switch on loop {next_select}, "
                    f"watching: {white_highlight}\'{focus_plane}\'{rst}{fade}]")
                if VERBOSE_MODE:
                    algo_header.append(f" | TTL values: {focus_plane_infocus}, {focus_plane_TTL}\n")
                else:
                    algo_header.append(f"{rst}\n")
                print(''.join(algo_header))
            if len(focus_plane_ids_scratch) > 0:
                print(f"{fade}Aircraft scratchpad: {focus_plane_ids_scratch}{rst}")
            elif len(focus_plane_ids_scratch) == 0:
                print(f"{fade}Aircraft scratchpad: {{}}{rst}")

        if altitude_multiplier != 1: # don't rely on `UNITS`
            vert_speed_unit = "m/s"
        else:
            vert_speed_unit = "ft/min"

        # aircraft readout section
        for aircraft in relevant_planes:
            try:
                print_info = []
                print_info.append(rst)
                # algorithm indicators
                if not NOFILTER_MODE:
                    if focus_plane == aircraft['ID']:
                        if not selection_override:
                            print_info.append(white_highlight)
                        else:
                            print_info.append(yellow_warning)
                    if focus_plane_ids_discard:
                        if aircraft['ID'] in focus_plane_ids_discard:
                            print_info.append(italic)
                if aircraft['Distressed']:
                    # this overrides the above colors
                    print_info.append(red_warning)

                if FOLLOW_THIS_AIRCRAFT == aircraft['ID']:
                    print_info.append("--> ")

                # counter, callsign, iso, id
                print_info.append(f"[{aircraft['Flyby']:03d}] ")
                print_info.append(f"{aircraft['Flight']}".ljust(8))
                print_info.append(f" ({aircraft['Country']}, ")
                print_info.append(f"{aircraft['ID']}".ljust(6))
                print_info.append(")")
                # this works even in NO_FILTER mode
                if aircraft['Distressed']:
                    print_info.append(" ***EMERGENCY*** ")
                print_info.append(" | ")

                # speed section
                print_info.append("SPD: ")
                if altitude_multiplier != 1:
                    print_info.append(f"{aircraft['Speed']:.1f}".rjust(6))
                else:
                    print_info.append(f"{aircraft['Speed']:.1f}".rjust(5))
                print_info.append(f"{speed_unit} @ ")
                print_info.append(f"{aircraft['Track']:.1f}°".rjust(6))
                print_info.append(" | ")
                # altitude section
                print_info.append("ALT: ")
                alt_i = aircraft['Altitude']
                if alt_i == 0 and aircraft['OnGround']:
                    # "ALT: 40000.0ft, "
                    # "ALT:    Ground, "
                    print_info.append(f"".rjust(len(altitude_unit) + 1))
                    print_info.append("Ground, ")
                else:
                    print_info.append(f"{alt_i:.1f}".rjust(7))
                    print_info.append(f"{altitude_unit}, ")
                print_info.append(f"{aircraft['VertSpeed']:.1f}".rjust(7))
                print_info.append(f"{vert_speed_unit}, ")
                print_info.append(f"{aircraft['Elevation']:.2f}°".rjust(6))
                print_info.append(" | ")
                # distance section
                print_info.append(f"DIST: {aircraft['Direction']}")
                print_info.append(f"{aircraft['Distance']:.2f}".rjust(6))
                if aircraft['NavigationAccuracy'] and aircraft['NavigationAccuracy'] <= 3:
                    print_info.append("?")
                print_info.append(f"{distance_unit} ")
                print_info.append("LOS")
                print_info.append(f"{aircraft['SlantRange']:.2f}".rjust(6))
                print_info.append(f"{distance_unit} ")
                # handle very rare edge case when there's no position data (occurs in NO_FILTER mode)
                if aircraft['Latitude'] and aircraft['Longitude']:
                    print_info.append(
                        (f"({aircraft['Latitude']:.3f}, "
                        f"{aircraft['Longitude']:.3f})").ljust(16)
                    )
                else:
                    print_info.append("None".ljust(16))
                print_info.append(" | ")
                # last section
                print_info.append("RSSI: ")
                print_info.append(f"{aircraft['RSSI']}".rjust(5))
                print_info.append("dBFS")
                if aircraft['Source'] == 'UAT':
                    print_info.append(" (UAT)")
                if VERBOSE_MODE:
                    print_info.append(" | AGE: ")
                    print_info.append(f"{aircraft['Staleness']:.1f}".rjust(4))
                    print_info.append("s")
                    if not NOFILTER_MODE: # print info the selection algorithm uses
                        print_info.append(" | A-RATE: ")
                        print_info.append(f"{aircraft['ApproachRate']:.3f}".rjust(8))
                        print_info.append(f"{speed_unit}")
                        print_info.append(" | NEXT POS: ")
                        if aircraft['FutureLatitude'] and aircraft['FutureLongitude']: # these can be None
                            print_info.append((f"({aircraft['FutureLatitude']:.6f}, "
                                               f"{aircraft['FutureLongitude']:.6f}) ").rjust(25))
                            print_info.append("- ")
                            print_info.append(f"{aircraft['FutureDistance']:.4f}".rjust(7))
                            print_info.append(f"{distance_unit}")
                        else:
                            print_info.append(" < Could not be calculated >")
                    print_info.append(f" | PRI: {aircraft['Priority']:02d}")
                    if aircraft['Registration'] is not None:
                        # longest registrations are from Panama & Laos, at 10 char
                        print_info.append(f" | REG: {aircraft['Registration'].ljust(10)}")
                    else:
                        print_info.append(" | REG: Unknown   ")
                    print_info.append(f" | SQWK: {aircraft['Squawk']}")
                # append operator info and aircraft type
                if aircraft['Operator']:
                    print_info.append(f" | {aircraft['Operator']}")
                    if aircraft['OperatorAKA']:
                        print_info.append(f" (a.k.a. \'{aircraft['OperatorAKA']}\')")
                    if aircraft['Telephony']:
                        print_info.append(f" - \"{aircraft['Telephony']}\"")
                    if aircraft['TrackingFlag'] != "None":
                        print_info.append(f" ({aircraft['TrackingFlag']} aircraft)")
                else:
                    if aircraft['Owner']:
                        print_info.append(f" | {aircraft['Owner']}")
                        if aircraft['TrackingFlag'] != "None":
                            print_info.append(f" ({aircraft['TrackingFlag']} aircraft)")
                    else:
                        match aircraft['TrackingFlag']:
                            case "None":
                                print_info.append(" | Private/Unknown")
                            case "LADD":
                                print_info.append(" | Private (LADD aircraft)")
                            case "Military":
                                print_info.append(" | Military aircraft")
                            case _: # note, PIA aircraft are not handled here because they always have an Operator (callsign)
                                print_info.append(" | Other kind of aircraft")
                if aircraft['AircraftDesc']:
                    print_info.append(f" | {aircraft['AircraftDesc']} (Type: {aircraft['ICAOType']}")
                    if aircraft['CategoryDesc'] != 'None':
                        print_info.append(f", {aircraft['CategoryDesc']})")
                    else:
                        print_info.append(")")
                elif not aircraft['AircraftDesc'] and aircraft['ICAOType'] != "None":
                    print_info.append(f" | Aircraft Type: {aircraft['ICAOType']}")
                    if aircraft['CategoryDesc'] != 'None':
                        print_info.append(f" ({aircraft['CategoryDesc']})")
                elif aircraft['CategoryDesc'] != 'None':
                    print_info.append(f" | Aircraft Type: {aircraft['CategoryDesc']}")

                # finally, print it all
                print_info.append(rst)
                print("".join(print_info))

            except Exception: # gracefully handle where it breaks
                main_logger.debug("Print routine could not read all the data.", exc_info=True)
                print("", flush=True)
                print(f"{yellow_warning}< Could not finish reading all data >{rst}")
                break

        api_str = []
        result = extract_API_results(focus_plane_api_results, focus_plane)

        if result:
            api_flight = result['Flight']
            api_aka = result['Identity']
            if PREFER_ICAO_CODES:
                api_orig = result['OriginICAO']
            else:
                api_orig = result['Origin']
            if api_orig is None: api_orig = "?"
            if PREFER_ICAO_CODES:
                api_dest = result['DestinationICAO']
            else:
                api_dest = result['Destination']
            if api_dest is None: api_dest = "?"
            api_dpart_time = result['Departure']
            if api_dpart_time is not None:
                api_dpart_delta = strfdelta(
                    (datetime.datetime.now(datetime.timezone.utc)
                    - api_dpart_time), "{H}h{M:02}m"
                )
            else:
                api_dpart_delta = "?"
            api_orig_name = result['OriginInfo'][0]
            api_orig_city = result['OriginInfo'][1]
            api_dest_name = result['DestinationInfo'][0]
            api_dest_city = result['DestinationInfo'][1]
            api_str.append("\n") # add space between the last plane info and this section
            if focus_plane_stats['OnGround']:
                api_str.append(f"{rst}{italic}Note: The below aircraft "
                                f"may have landed since the API was last checked.{rst}\n")
            api_str.append(f"{blue_highlight}API results for "
                            f"{white_highlight}{api_flight}{blue_highlight}")
            if api_aka and api_flight != api_aka:
                api_str.append(f" ({api_aka})")
            api_str.append(": ")
            api_str.append(f"[ {api_orig} ] --> [ {api_dest} ], {api_dpart_delta} flight time{rst}")
            api_str.append(f" | {italic}")
            if api_orig_name is not None: # known airport reported
                if api_dest_name is not None:
                    api_str.append(f"{api_orig_name} ({api_orig_city}) to {api_dest_name} ({api_dest_city})")
                else: # position-only, no given destination
                    api_str.append(f"Departed from {api_orig_name} ({api_orig_city})")
            else: # coordinate-based origin, almost always has a nearby city as a result
                if api_orig_city:
                    api_str.append(f"First seen near {api_orig_city}")
            match result['Status']:
                case 1:
                    api_str.append("(No API result)")
                case 2:
                    api_str.append("Error: This API call returned a non HTTP-200 code, check the logs.")
                case 3:
                    api_str.append("Error: This API call encountered a connection error or timeout, check the logs.")
                case 4:
                    api_str.append(" [Cached result]")
            api_str.append(f"{rst}")
            print("".join(api_str))

        # process `receiver_stats`
        gain_str = "N/A"
        noise_str = "N/A"
        loud_str = "N/A"
        if receiver_stats['Gain'] is not None:
            gain_str = f"{receiver_stats['Gain']}"
        if receiver_stats['Noise'] is not None:
            noise_str = f"{receiver_stats['Noise']}dB"
        if receiver_stats['Strong'] is not None:
            if not is_airspy:
                loud_str = f"{receiver_stats['Strong']:.1f}%"
            else:
                loud_str = f"{receiver_stats['Strong']:.1f}"

        # collate general info
        gen_info = []
        gen_info_str = ""
        if VERBOSE_MODE:
            gen_info.append("> ")
            if DUMP1090_IS_AVAILABLE:
                gen_info.append(f"dump1090: {URL}")
                if DUMP978_JSON is not None:
                    gen_info.append(", dump978: ")
                    if USING_FILESYSTEM_978:
                        gen_info.append(f"{DUMP978_JSON[:-14]}")
                    else:
                        gen_info.append(f"{DUMP978_JSON[:-19]}")
                if CURRENT_IP:
                    gen_info.append(f" | Running on {CURRENT_IP} ({HOSTNAME}) as {CURRENT_USER}")
                gen_info_str = "".join(gen_info)
            else:
                gen_info.append("< NO CONNECTED RECEIVER >")
                if CURRENT_IP:
                    gen_info.append(f" | Running on {CURRENT_IP} ({HOSTNAME}) as {CURRENT_USER}")
                gen_info_str = "".join(gen_info)

        # --- begin footer section ---
        if plane_count >= 8:
            if filter_stat_str_1:
                print(filter_stat_str_1[:-1]) # don't print the newline
            if display_unavailable_str:
                print(display_unavailable_str)

        # plane/receiver stats line
        plane_stats = []
        plane_stats.append(f"\n{fade}") # add some space from the rest of the output
        if not NOFILTER_MODE:
            plane_stats.append(f"> Detected {general_stats['Tracking']} aircraft, {plane_count} aircraft in range, ")
        else:
            plane_stats.append(f"> {rst}{white_highlight}Tracking {general_stats['Tracking']} aircraft{rst}{fade}, ")
        plane_stats.append(f"max range: {general_stats['Range']:.2f}")
        if combined_feed:
            plane_stats.append("*")
        plane_stats.append(f" {distance_unit}")
        plane_stats.append(f" (RMS {general_stats['Average']:.2f}")
        plane_stats.append(f", peak {general_stats['Max']:.2f})")
        print("".join(plane_stats))

        # API status line
        if API_KEY:
            if not api_limiter_reached():
                print((f"> API stats for today: {api_hits[0]} success, {api_hits[1]} fail, "
                       f"{api_hits[2]} no data, {api_hits[3]} cache hits | "
                       f"Estimated cost: ${estimated_api_cost:.3f}"))
            elif API_cost_limit_reached:
                print(f"> {rst}{yellow_text}API cost limit (${API_COST_LIMIT:.2f}) reached. "
                      f"API calls have stopped.{rst}{fade}")
            elif API_schedule_triggered:
                print("> API schedule triggered. Currently, no API calls are being made this hour.")
            elif API_daily_limit_reached:
                print(f"> API daily limit ({API_DAILY_LIMIT}) reached. No more API calls for the rest of today.")

        # flyby stats line
        flyby_str = []
        flybytext = "flybys" if not NOFILTER_MODE else "flights tracked"
        flyby_str.append(f"> Total {flybytext} today: {len(unique_planes_seen)}")
        if not NOFILTER_MODE:
            flyby_str.append(f" | Aircraft selections: {selection_events}")
            if VERBOSE_MODE or high_priority_events > 0:
                flyby_str.append(f" | Events: {high_priority_events} High-Priority")
                flyby_str.append(f" | Plane load: {plane_load[0]:.3f}")
                if VERBOSE_MODE:
                    flyby_str.append(f", {plane_load[1]:.1f}s")
        print("".join(flyby_str))

        main_stat = []
        main_stat.append(f"{rst}{fade}> {dump1090}")
        if DUMP978_JSON is not None:
            main_stat.append("+dump978")
        main_stat.append(f" response {process_time[0]:.3f} ms | ")
        main_stat.append(f"Processing {(process_time[1]+process_time2[1]+process_time2[2]):.3f} ms | ")
        if not NODISPLAY_MODE:
            main_stat.append(f"Avg frame render {process_time[3]:.3f} ms, {display_fps:.1f} FPS")
        else:
            main_stat.append(f"Last console print {process_time2[0]:.3f} ms")
        if API_KEY:
            main_stat.append(f" | Last API response {process_time[2]:.3f} ms")
        print("".join(main_stat))

        # receiver stuff
        if not is_airspy:
            print(f"> Receiver stats: Gain {gain_str}, Noise {noise_str}, Strong signals {loud_str}")
        else:
            plane_stats.append(f"> Receiver stats: Gain {gain_str}, Noise {noise_str}, Preamble filter {loud_str}")

        # weather stuff
        wx_str = []
        if WX_API_data:
            wx_str.append(f"> Weather at {WX_API_data['site_name']}: ")
            wx_str.append(f"{WX_API_data['condition_desc']}, ")
            if (temp_ := WX_API_data['temp']):
                wx_str.append(f"{temp_:.1f}°{WX_API_data['temp_unit']} | ")
            else:
                wx_str.append("N/A° | ")
            wx_str.append("winds ")
            if (winds_ := WX_API_data['wind_speed']) > 0:
                wx_str.append(f"{winds_:.1f}{WX_API_data['wind_speed_unit']} "
                              f"@ {WX_API_data['wind_dir']}° | ")
            else:
                wx_str.append("Calm | ")
            wx_str.append("vis ")
            if (vis_ := WX_API_data['visibility']):
                wx_str.append(f"{vis_:.2f}{WX_API_data['distance_unit']}")
            else:
                wx_str.append("N/A")
            wx_str.append(", ceil ")
            if (ceil_ := WX_API_data['ceiling']):
                wx_str.append(f"{ceil_:.0f}{WX_API_data['ceiling_elevation_unit']}, ")
            else:
                wx_str.append("N/A, ")
            if (dew_p := WX_API_data['dew_point']):
                wx_str.append(f"dew point {dew_p:.1f}°{WX_API_data['temp_unit']}")
            else:
                wx_str.append("N/A°")
            if VERBOSE_MODE:
                wx_str.append(f" | S:{WX_API_data['successful_calls']} F:{WX_API_data['failed_calls']}")
                wx_str.append(f" R:{WX_API_data['response_time_ms']}ms")
            print("".join(wx_str))

        # verbose stats line 1
        verbose_stats = []
        if VERBOSE_MODE:
            verbose_stats.append("> ")
            if not NODISPLAY_MODE:
                verbose_stats.append(f"Last console print {process_time2[0]:.3f} ms | ")
            verbose_stats.append(f"Display formatting {process_time2[1]:.3f} ms | ")
            verbose_stats.append(f"json parsing {process_time2[2]:.3f} ms | ")
            verbose_stats.append(f"Filtering+algorithm {process_time[1]:.3f} ms")
            print("".join(verbose_stats))

        # process info line
        process_str = []
        process_str.append(f"> CPU & memory usage: {resource_usage[0]:.1f}% overall CPU")
        if resource_usage[2]:
            process_str.append(f" @ {resource_usage[2]:.1f}°C")
        process_str.append(f" | {resource_usage[1]:.3f} MiB")
        if VERBOSE_MODE:
            process_str.append(f" | Data processed since start: {(runtime_sizes[1] / 1073741824):.3f} GiB")
            process_str.append(f", API data: {(runtime_sizes[2] / 1048576):.3f} MiB")
        print("".join(process_str))

        # verbose stats line 2 (json stats)
        json_details = []
        if VERBOSE_MODE:
            json_details.append(f"> json details: {runtime_sizes[0] / 1024:.3f} KiB")
            if process_time[0] != 0:
                json_details.append(
                    " | Transfer speed: "
                    f"{(runtime_sizes[0] * 1000)/(process_time[0] * 1048576):.3f} "
                    "MiB/s | "
                )
            else:
                json_details.append(" | Transfer speed: 0 MiB/s | ")
            if process_time2[2] != 0:
                json_details.append(
                    "Processing speed: "
                    f"{(runtime_sizes[0] * 1000)/(process_time2[2] * 1048576):.3f} "
                    "MiB/s"
                )
            else:
                json_details.append("Processing speed: 0 MiB/s")
            if WRITE_STATE:
                json_details.append(f" | Export processing: {process_time2[3]:.3f} ms")
            print("".join(json_details))

        # verbose stats line 3 (timing info)
        json_details_2 = []
        if VERBOSE_MODE:
            json_details_2.append(f"> Timing control: dump1090 age {dump1090_json_age[0]:.3f}s")
            if DUMP978_JSON is not None:
                json_details_2.append(f", dump978 age {dump1090_json_age[1]:.3f}s")
            json_details_2.append(f" | Drift correction next loop: {lockstep_corrector * 1000:.3f}ms")
            json_details_2.append(f" | Detected time offset: {determined_time_offset:.3f}s")
            print("".join(json_details_2))

        # verbose stats line 4 (database stuff)
        if (VERBOSE_MODE or NOFILTER_MODE) and DATABASE_CONNECTED:
            print(
                "> Database stats: "
                f"Total queries: {database_stats[0]}, empty results: {database_stats[1]},"
                f" errors: {database_stats[2]} | Retrieval times:"
                f" {database_stats[3]:.3f} ms avg, {database_stats[4]:.3f} ms last"
            )

        # verbose stats line 5 (API results cache)
        if VERBOSE_MODE and API_cache_present:
            print(
                "> API cache stats: "
                f"Total queries: {api_db_performance[0]}, "
                f"{api_db_performance[6]}/{api_db_performance[1]} hits/misses,"
                f" errors: {api_db_performance[2]}, commits: {api_db_performance[5]} | Retrieval times:"
                f" {api_db_performance[3]:.3f} ms avg, {api_db_performance[4]:.3f} ms last "
            )

        if VERBOSE_MODE:
            print(gen_info_str)

        # error stats line(s)
        if dump1090_failures > 0:
            print(f">{rst}{yellow_text} {dump1090} communication failures since start: "
                  f"{dump1090_failures} | Watchdog triggers: {watchdog_triggers}{rst}{fade}")
        if VERBOSE_MODE and display_failures > 0:
            print(f">{rst}{yellow_text} Display rendering failures: {display_failures}{rst}{fade}")

        # user reminder line
        if INSIDE_TMUX:
            print(f">{italic} Use \'Ctrl+B D\' to detach from this session. "
                  f"Ctrl+C to exit -and- quit FlightGazer.{rst}", flush=True)
        else:
            print(f">{italic} Ctrl+C to exit -and- quit FlightGazer. "
                  f"Closing this window will uncleanly terminate FlightGazer.{rst}", flush=True)

        process_time2[0] = round((time.perf_counter() - print_time_start)*1000, 3)
        dispatcher.send(message='', signal=LOOP_WORK_COMPLETE, sender=PrintToConsole.print_to_console)

    def run_loop(self):
        def keep_alive():
            self.loop.call_later(1, keep_alive)
        keep_alive()
        self.loop.run_forever()

    def end_thread(self, message):
        self.loop.stop()

def main_loop_generator() -> None:
    """ Our main `LOOP` generator. Only generates/publishes data for subscribers to interpret.
    (an homage to Davis Instruments `LOOP` packets for their weather stations).
    This is the main orchestrator for FlightGazer once the main loop is started.
    Includes all other sub-functions necessary to retrieve, parse, filter, and track the data. """

    def flyby_tracker(input_ID: str) -> None:
        """ Adds given plane ID to `unique_planes_seen` list. """
        global unique_planes_seen
        def add_entry() -> None:
            unique_planes_seen.append(
                {
                "ID": input_ID,
                "Time": time.monotonic(),
                "Flyby": len(unique_planes_seen) + 1
                }
            )
        stale_age = FLYBY_STALENESS * 60 # seconds
        time_now = time.monotonic()

        # special case when there aren't any entries yet
        if len(unique_planes_seen) == 0:
            add_entry()
            return

        for entry in reversed(unique_planes_seen):
            # search backwards through list
            if entry['ID'] == input_ID:
                if (time_now - entry['Time']) < stale_age:
                    # Programmer's note: if you want to update the
                    # timestamp for this flyby you'll need to update the
                    # dict at the list index using this:
                    # def enumerate_reversed(iter):
                    #     for index in range(len(iter) -1, -1, -1):
                    #         yield (index, iter[index])
                    # and do:
                    # for index, entry in enumerate_reversed(unique_planes_seen):
                    #   unique_planes_seen[index]['Time'] = time.monotonic()
                    #
                    # However, this is 2-3x as slow.
                    return # if we recently have seen this plane
                else:
                    add_entry()
                    return
        # finally, if we don't find the entry, add a new one
        add_entry()

    def flyby_extractor(input_ID: str) -> int:
        """ Find the "flyby" number associated with a plane's ID. """
        for entry in reversed(unique_planes_seen):
            if entry['ID'] == input_ID:
                return entry['Flyby']
        return 0

    def elevation_and_slant(greatcircle_dist: float, altitude: float) -> tuple[float, float]:
        """ Calculates elevation angle and slant range based on given distance and altitude.
        NB: this function assumes the site elevation is 0 relative to the target, eg,
        we are looking at the local horizon. Additionally, this returns the 'real'
        elevation angle and line-of-sight distance unaffected by atmospheric conditions
        as we already have a generally accurate location of the target.
        Returns `0.0, 0.0` if distance is zero.
        Excellent references: https://www.ngs.noaa.gov/CORS/Articles/SolerEisemannJSE.pdf
        https://commons.wikimedia.org/wiki/File:Fade_regions.jpg """
        if greatcircle_dist <= 0:
            return 0., 0.
        # calculate apparent drop in height to account for Earth's curvature, with radius in nautical miles
        drop_in_height = 3440 * (1 - math.cos(greatcircle_dist / (3440 * distance_multiplier)))
        # normalize all measurements to nautical miles; 6076.115 = feet per nautical mile
        dist_nm = (greatcircle_dist / distance_multiplier)
        alt_nm = altitude / (altitude_multiplier * 6076.115)
        alt_apparent = alt_nm - drop_in_height
        slant_range = math.sqrt(dist_nm**2 + alt_nm**2)
        return round(math.degrees(math.atan2(alt_apparent, dist_nm)), 6), round(slant_range * distance_multiplier, 6)

    def future_position(lat0: float,
            lon0: float,
            spd: float,
            heading: float,
            location_age: float = 0,
            track_rate: float = 0
            ) -> tuple[float|None, float|None]:
        """ Calculate a future coordinate given an initial position (latitude, longitude), speed, and heading.
        Returns an estimated coordinate based on `LOOP_INTERVAL` time in the future.
        If no position is given, this returns a tuple of (`None`, `None`).
        If speed is zero, just returns the input coordinates.
        Optionally provide a `location_age` (in seconds) and `track_rate` (degrees/sec) to further refine the estimation.
        If `LOOP_INTERVAL - location_age` is negative, returns (None, None).
        This doesn't give *exact* results as there are other variables that need to be accounted for
        (such as winds, GPS accuracy on the plane, acceleration, floating point precision, and so on) but this is good enough for the selection algorithm.
        Assumes the Earth is a sphere (and at the scales we're dealing with, doing WGS84 calculations absolutely unnecessary).
        Someone asked for this over on https://physics.stackexchange.com/a/689642; this is a solution. """
        if lat0 is None or lon0 is None or heading is None:
            return None, None
        if spd is None or spd == 0:
            return lat0, lon0

        earth_radius = 3400 # in nautical miles
        lat0 = math.radians(lat0)
        lon0 = math.radians(lon0)
        time_offset = LOOP_INTERVAL + location_age
        if time_offset < 0:
            return None, None
        heading = math.radians(heading + (track_rate * time_offset))
        # Normalize to nautical miles per second, then convert to angular distance
        dist_assumed = (spd * time_offset) / (3600 * speed_multiplier)
        theta = dist_assumed / earth_radius
        lat1 = math.asin(math.sin(lat0) * math.cos(theta) +
                        math.cos(lat0) * math.sin(theta) * math.cos(heading))

        lon1 = lon0 + math.atan2(math.sin(heading) * math.sin(theta) * math.cos(lat0),
                                math.cos(theta) - math.sin(lat0) * math.sin(lat1))

        # Convert back to degrees
        lat1_deg = math.degrees(lat1)
        lon1_deg = (math.degrees(lon1) + 540) % 360 - 180  # normalize
        return lat1_deg, lon1_deg

    priority_lookup: dict = { # this is ordered based on the readsb docs
    'None': 0, # this is for compatibility reasons as not all dump1090 decoders embed a 'type'
    'adsb_icao': 1,
    'adsb_icao_nt': 2,
    'adsr_icao': 3,
    'tisb_icao': 4,
    'adsc': 5,
    'mlat': 6,
    'other': 7,
    'mode_s': 8,
    'adsb_other': 9,
    'adsr_other': 10,
    'tisb_other': 11,
    'tisb_trackfile': 12,
    'unknown': 13
    }
    """ Map the broadcast type to a priority table, returns an int. """

    category_description: dict = { # Emitter Category ADS-B DO-260B 2.2.3.2.5.2
    'A1': 'Light (<15500 lbs)',
    'A2': 'Small (15500-75000 lbs)',
    'A3': 'Large (75000-300000 lbs)',
    'A4': 'High Vortex Large (75000-300000 lbs)',
    'A5': 'Heavy (>300000 lbs)',
    'A6': 'High Performance (>5G & 400kts)',
    'A7': 'Rotorcraft',
    'B1': 'Glider/Sailplane',
    'B2': 'Lighter-than-air',
    'B3': 'Parachutist/Skydiver',
    'B4': 'Ultralight/Hang-Glider/Paraglider',
    'B6': 'Unmanned Aerial Vehicle',
    'B7': 'Space Vehicle',
    'C1': 'Surface Vehicle (Emergency)',
    'C2': 'Surface Vehicle (Service)',
    'C3': 'Fixed Ground Obstacle',
    'C4': 'Cluster Obstacle',
    'C5': 'Line Obstacle',
    'A0': 'Powered Aircraft (Unspecified)',
    'B0': 'Unpowered Aircraft (Unspecified)',
    'C0': 'Vehicle or Ground Installation (Unspecified)'
    }

    def dump1090_heartbeat() -> list | None:
        """ Checks if dump1090 service is up and returns the parsed json file(s) as a list of nested dictionaries.
        If service is down/times out, returns None. Returned list can be empty (still valid). Most of the processing time occurs here.
        This function is also the most vital for FlightGazer's normal operation (hence, "heartbeat"). """
        if not DUMP1090_IS_AVAILABLE: return None
        global process_time, process_time2, runtime_sizes

        def get_data(source: str, is_using_local: bool) -> tuple[list, float, float, float, float]:
            """ Get our json, returns a tuple of: all aircraft, response time (ms), json deserializing time (ms)
            file size (bytes), and Unix timestamp inside the json """
            load_start = time.perf_counter()
            if is_using_local:
                try:
                    with open(Path(source), 'rb') as _data:
                        # doing this is slightly slower (~5%) than just doing json.load(_data)
                        # we do it this way for the "response" stat and to get the file size
                        s = _data.read()
                        load_end = round((time.perf_counter() - load_start) * 1000, 3)
                        filesize = len(s)
                    json_parse = time.perf_counter()
                    if ORJSON_IMPORTED:
                        aircraft_data_tmp = orjson.loads(s)
                    else:
                        aircraft_data_tmp = json.loads(s)
                except FileNotFoundError as e: # case when the dump1090 service is down or being updated
                    main_logger.debug(f"{e}")
                    raise
            else:
                _req = session.get(source, headers=USER_AGENT, timeout=LOOP_INTERVAL * 1.9)
                load_end = round((time.perf_counter() - load_start) * 1000, 3)
                _req.raise_for_status()
                filesize = len(_req.content)
                json_parse = time.perf_counter()
                if ORJSON_IMPORTED:
                    aircraft_data_tmp = orjson.loads(_req.content)
                else:
                    aircraft_data_tmp = json.loads(_req.content)
            json_end = round((time.perf_counter() - json_parse) * 1000, 3)
            return aircraft_data_tmp.get('aircraft', []), load_end, json_end, filesize, aircraft_data_tmp.get('now', 0)

        try:
            aircraft_data = []
            if not USING_THREADPOOL: # basic dump1090 handling, no threadpool overhead
                (aircraft_data,
                 process_time[0],
                 process_time2[2],
                 runtime_sizes[0],
                 timestamp) = get_data(DUMP1090_JSON, USING_FILESYSTEM)
                runtime_sizes[1] += runtime_sizes[0]
                dump1090_json_age[0] = (
                    time.time() - timestamp
                    if timestamp != 0
                    else time.time() - ((process_time[0] + process_time2[2]) / 1000)
                )
            else:
                dump1090wait = data_threadpool.submit(get_data, DUMP1090_JSON, USING_FILESYSTEM)
                dump978wait = data_threadpool.submit(get_data, DUMP978_JSON, USING_FILESYSTEM_978)
                dump1090_response = None
                dump978_response = None
                done, not_done = CF.wait(
                    [dump1090wait, dump978wait],
                    timeout=LOOP_INTERVAL * 0.91,
                    return_when="ALL_COMPLETED"
                )
                for future in done:
                    if future == dump1090wait:
                        dump1090_response = future.result()
                    elif future == dump978wait:
                        dump978_response = future.result()

                for future in not_done:
                    if future == dump1090wait:
                        raise TimeoutError("Timeout waiting for dump1090 data.")
                    elif future == dump978wait:
                        raise TimeoutError("Timeout waiting for dump978 data.")

                aircraft_data_1090 = dump1090_response[0]
                aircraft_data_978 = dump978_response[0]
                process_time[0] = max(dump1090_response[1], dump978_response[1])
                process_time2[2] = dump1090_response[2] + dump978_response[2]
                runtime_sizes[0] = dump1090_response[3] + dump978_response[3]
                runtime_sizes[1] += runtime_sizes[0]
                dump1090_json_age[0] = (
                    time.time() - dump1090_response[4]
                    if dump1090_response[4] != 0
                    else time.time() - ((process_time[0] + process_time2[2]) / 1000)
                )
                dump1090_json_age[1] = (
                    time.time() - dump978_response[4]
                    if dump978_response[4] != 0
                    else time.time() - ((process_time[0] + process_time2[2]) / 1000)
                )

                aircraft_data_1090.extend(aircraft_data_978) # append dump978 data into dump1090 data
                aircraft_data = aircraft_data_1090

            return aircraft_data

        # cover the rare instance the loop tries to run again
        # during the main cleanup process after shutting down the threadpool
        except RuntimeError:
            time.sleep(5) # should be long enough for the cleanup to complete and the main thread to exit
            main_logger.critical("You shouldn't be able to see this. Lucky you.") # you cooked...
            # ...if you reach this point, this isn't just well done, it's congratulations
            raise SystemExit("FlightGazer: How are you seeing this? lmao")

        except Exception as e:
            main_logger.debug(f"Error fetching or decoding json ({e})", exc_info=False)
            return None

    def dump1090_loop(dump1090_data: list[dict]) -> tuple[dict, list]:
        """ Our dump1090 json filter and internal formatter. Must be fed by a valid `dump1090_heartbeat()` response.
        Returns a dictionary and a list.
        - dictionary: general stats to be updated per loop.
            - Tracking = total planes being tracked at current time
            - Range = maximum range of tracked planes from your location (in selected units)
            - Average = root mean square of the distances for all tracked aircraft
            - Max = farthest aircraft distance today
        - list: list of nested dictionaries that describes each plane found within `HEIGHT_LIMIT` and `RANGE` and updates per loop.
        If no planes are found or location is not set, this will return an empty list. With `NOFILTER_MODE` enabled, this is every plane
        detected by the receiver(s).
            - ID: ICAO hex of aircraft
            - Flight: Callsign (falls back to registration and finally hex)
            - Country: Returns two letter ISO code based on ICAO hex
            - Altitude: Plane's altitude in the selected units. Returns 0 if can't be determined or if the plane is on the ground.
            - Speed: Plane's ground speed in selected units. Returns 0 if can't be determined.
            - Distance: Plane's distance from your location in the selected units. Returns 0 if location is not defined.
            - Direction: Cardinal direction of plane in relation to your location. Returns an empty string if location is not defined.
            - DirectionDegrees: Actual degree direction of plane. Returns 0 if location is not defined.
            - Latitude
            - Longitude
            - Track: Plane's track over ground in degrees
            - VertSpeed: Plane's rate of altitude change
            - RSSI: Plane's average signal power in dBFS
            - Elevation: Plane's elevation angle in degrees
            - SlantRange: Plane's direct line-of-sight distance from your location in the selected units.
            - Operator: Plane's associated airline (if available), defaults None
            - Telephony: Plane's telephonic call-sign (if available), defaults None
            - OperatorAKA: Plane's airline as more commonly known (if available), defaults None
            - Owner: Plane's owner (usually different than Operator), defaults None
            - ICAOType: ICAO type code for the plane (eg. A380), defaults to string "None"
            - CategoryDesc: Characteristics of the ADS-B unit, defaults to string "None"
            - AircraftDesc: The type of plane (if available, includes year if available), defaults None
            - TrackingFlag: What the plane is operating as (eg: LADD, military), represented as a string, defaults as string "None"
            - Registration: Plane's registration (if available), defaults None
            - Squawk: 4 digit octal code assigned to the plane by ATC
            - Priority: Value representing how "good" the data is. Closer to 0 = best, defaults to 0
            - Source: Source of the data, either 'ADS-B' or 'UAT'
            - OnGround: Additional context for when Altitude is 0; True if actually on the ground, False if the altitude could not be determined.
            - Distressed: True if an aircraft is emitting a distress code (squawking 7500, 7600, 7700), False otherwise.
            - NavigationAccuracy: Categorical representaion of position accuracy, higher better. Defaults None.
            - ApproachRate: Plane's approach rate to your location based on speed unit (always 0 when NOFILTER_MODE is enabled)
            - FutureLatitude: Estimated next latitude of the plane based on heading, speed, and LOOP_INTERVAL. Defaults None, always None when NOFILTER_MODE is enabled
            - FutureLongitude: Same as above, but for longitude
            - FutureDistance: Estimated next distance for the plane. Defaults None, always None when NOFILTER_MODE is enabled
            - Flyby: The cardinal index of this plane we saw today (ex: 'abcdef' is the 98th plane that flew by today)
            - Staleness: Age of the position data of the plane, in seconds
            - Timestamp: Timestamp of this data packet
        """
        """ **NOTE** In a future release, this may be replaced by a dataclass object for maintainablity.
        This will require a significant rewrite with many other parts of this script within a single update.
        This comment should remain here until it is decided to move along with this direction or scrapping the idea. """
        # refer to https://github.com/wiedehopf/readsb/blob/dev/README-json.md on relevant json keys
        # auxiliary info: https://github.com/sdr-enthusiasts/docker-adsb-ultrafeeder?tab=readme-ov-file#tar1090-core-configuration

        def ensure_unique(dicts: list, matching_key: str, key_name_to_compare: str) -> list:
            """ Given a list of dictionaries that always has `matching_key` keys, check the values of `matching_key`.
            If there are duplicate entries with the same `matching_key` values, keep the one with the "best" value of `key_name_to_compare`.
            The value for key `key_name_to_compare` should be a number; other types will break this.
            Returns the input list with duplicates removed. """
            seen = {}
            for d in dicts:
                try:
                    id_ = d[matching_key]
                    if (
                        id_ not in seen
                        or abs(d[key_name_to_compare])
                        < abs(seen[id_][key_name_to_compare])
                    ):
                        # in this case, we choose based on the priority value; closer to 0 = best
                        # in case of a tie, keep the first occurrence
                        seen[id_] = d
                except KeyError:
                    continue
            return list(seen.values())

        def data_arbitrator(loop_packet_dict: dict, database_result: dict) -> dict:
            """ Compares the data from database to the current data of the loop's data and
            updates values to the database's result if applicable. Returns the loop data dictionary with these values.
            This assumes the database data is the most accurate available. """
            if database_result['reg']:
                loop_packet_dict['Registration'] = database_result['reg']
            # eliminate false positive result when an aircraft has a callsign that corresponds to an airline
            # see: comments in `operator_lookup()`
            if loop_packet_dict['Flight'] == database_result['reg'].replace("-", ""):
                loop_packet_dict['Operator'] = None
                loop_packet_dict['Telephony'] = None
            # if callsign fell back to the ICAO hex, try to replace it with the registration
            if ((loop_packet_dict['Flight'] == database_result['icao'].lower())
                 and database_result['reg']):
                loop_packet_dict['Flight'] = database_result['reg']
            if loop_packet_dict['Owner'] is None and database_result['ownop']:
                loop_packet_dict['Owner'] = database_result['ownop']
            if loop_packet_dict['AircraftDesc'] is None and database_result['desc']:
                adesc = database_result['desc']
                ayear = database_result['year']
                if adesc and ayear:
                    loop_packet_dict['AircraftDesc'] = f"{ayear} {adesc}"
                else:
                    loop_packet_dict['AircraftDesc'] = adesc
            if loop_packet_dict['ICAOType'] == 'None' and database_result['type']:
                    loop_packet_dict['ICAOType'] = database_result['type']
            if database_result['flags'] != 0:
                if database_result['flags'] == 1:
                    loop_packet_dict['TrackingFlag'] = "LADD"
                elif database_result['flags'] == 10:
                    if ( # heuristic for determining if a plane is operating under PIA (the cross-checked ICAOs have '10' as their flag in the database)
                        (loop_packet_dict['ID'] or '').lower().startswith('a') # PIA only operates in the United States
                        # PIA aircraft operate under one of these companies' callsigns (DCM, FFL, FWR, XAA)
                        and (loop_packet_dict['Flight'] or '').upper().startswith(('DCM', 'FFL', 'FWR', 'XAA'))
                    ):
                        loop_packet_dict['TrackingFlag'] = "PIA"
                        loop_packet_dict['Registration'] = None # can't tie or calculate a reg based off its ICAO
                    else:
                        loop_packet_dict['TrackingFlag'] = "Military"
                else:
                    loop_packet_dict['TrackingFlag'] = "Other"

            return loop_packet_dict

        if dump1090_data is None:
            return {'Tracking': 0, 'Range': 0}, []
        total: int = 0
        max_range: float = 0.
        ranges = []
        planes = []
        farplanes = []
        # Optimization tweak when using NOFILTER_MODE to reduce function calls:
        # recall that NOFILTER_MODE may track hundreds of planes; we'd rather do this once instead
        # of having to do this for each plane on every refresh. Plus the timing info no longer needs
        # to be as precise or as accurate as the selection algorithm
        # (approach rate and future position calculations) isn't used
        reference_time = time.monotonic()

        # in case location updates mid-processing
        rlat_ = rlat
        rlon_ = rlon

        if not NOFILTER_MODE: # insert priority values into the data for use in the deduplication algorithm
            for i, dict_ in enumerate(dump1090_data):
                dump1090_data[i]['priority'] = priority_lookup.get(
                    dict_.get('type', 'None')
                )
            if len(dump1090_data) > 1:
                dump1090data_ = ensure_unique(dump1090_data, 'hex', 'priority')
            else:
                dump1090data_ = dump1090_data
        else:
            dump1090data_ = dump1090_data

        for a in dump1090data_:
            # ===== get bare minimum info =====
            seen_pos = a.get('seen_pos')
            broadcast_type = a.get('type', 'None')
            hex_ = a.get('hex', "?")
            squawk = a.get('squawk')
            priority_value = a.get(
                'priority',
                priority_lookup.get(broadcast_type)
            )

            # ===== filter planes that have valid tracking data and were seen recently =====
            if (
                seen_pos is None
                or seen_pos > LOCATION_TIMEOUT
                or hex_ in IGNORE_AIRCRAFT_ICAOS
                or (not NOFILTER_MODE
                    and priority_value > 11)
            ):
                continue
            total += 1

            # ===== get our distance =====
            lat = a.get('lat')
            lon = a.get('lon')
            nac_p = a.get('nac_p')
            if lat == lon == 0: # prefilter for case when there's an invalid location
                lat = lon = None
            if LOCATION_IS_SET and lat is not None:
                # readsb does this calculation already, try to use it first
                distance = a.get('r_dst')
                # NB: doing `distance = a.get('r_dst', greatcircle())` is slower as `get()` needs to
                # calculate the fallback value even when 'r_dst' is a valid key. Checking if the key exists
                # beforehand prevents having to make unnessary function calls as this would lead to having to calculate
                # distance for each plane on every loop.
                # From testing, using the current layout is now up to 1.5x faster over time, as long as we're connected to readsb.
                if distance is None:
                    distance = greatcircle(rlat_, rlon_, lat, lon)
                else: # don't forget to scale to the selected units if we're reading directly from readsb
                    distance = distance * distance_multiplier
            else:
                distance = 0
            ranges.append(distance)

            # ===== special filtering flags =====
            really_far = False # flag for indicating if a plane is worthy of being tracked by the dxing logic
            if distance >= BEYOND_LOS_LIMIT / distance_multiplier:
                really_far = True
            normal_operation = False
            if (
                not NOFILTER_MODE
                and (0 < distance < RANGE)
            ):
                normal_operation = True
            is_distressed = False # flag if a plane is squawking a distress code (7500, 7600, or 7700)
            match squawk:
                case '7500' | '7600' | '7700':
                    is_distressed = True
                case _:
                    is_distressed = False
            bypass_all = False
            if (
                NOFILTER_MODE
                or hex_ == FOLLOW_THIS_AIRCRAFT
                or is_distressed
                or really_far
            ):
                bypass_all = True
            # note on the `really_far` flag used above:
            # during normal operation, if a distant plane is detected, its data
            # is excluded from the main relevant planes list and handled by `DistantDeterminator`.
            # Thus, this plane will:
            # - never trigger the display or console output
            # - won't start the normal tracking routines
            # - still count towards the total tracking count

            # fun edge case to deal with
            real_far_exclusion_bypass = False
            if really_far and (hex_ == FOLLOW_THIS_AIRCRAFT or is_distressed):
                real_far_exclusion_bypass = True

            # ===== range and ground-detection filtering =====
            if bypass_all or normal_operation:
                alt_g = a.get('alt_geom') # more accurate
                alt_b = a.get('alt_baro') # baseline altitude
                is_on_ground = False
                if alt_g:
                    # override the geometric altitude when on the ground
                    if alt_b and alt_b == "ground":
                        alt = 0
                        is_on_ground = True
                    else:
                        alt = alt_g
                else:
                    alt = alt_b
                # always give alt a numerical value
                if alt is None or alt == "ground":
                    if alt == "ground":
                        is_on_ground = True
                    alt = 0
                alt = alt * altitude_multiplier
                gs = a.get('gs', 0)
                if is_on_ground and not NOFILTER_MODE:
                    if NO_GROUND_TRACKING:
                        if total > 0: # don't count this aircraft
                            total -= 1
                        continue
                    # don't consider grounded planes/ground implements which are stationary
                    if gs == 0:
                        continue
                    # don't consider distressed aircraft on the ground and outside main tracking area
                    if is_distressed and (distance >= RANGE or distance == 0):
                        continue

                # =====
                # finally, altitude filtering.
                # if a plane passes this, we grab all the info and append to
                # the relevant planes list
                # Recall: when using NO_FILTER mode, HEIGHT_LIMIT is set to a ridiculous value
                # =====
                if alt < HEIGHT_LIMIT or bypass_all:
                    flight = a.get('flight')
                    rssi = a.get('rssi', 0)
                    vs = a.get('geom_rate', a.get('baro_rate', 0))
                    # special case for vertical speed: feet/min -> m/s
                    if altitude_multiplier != 1: # don't rely on `UNITS`
                        vs = round(vs * 0.00508, 1)
                    track = a.get('track', 0)
                    gs = round(gs * speed_multiplier, 3)
                    if 'uat_version' in a:
                        source = 'UAT'
                    else:
                        source = 'ADS-B'
                    if LOCATION_IS_SET:
                        # readsb also does this calculation, try to use it first and have the fallback ready
                        direc, direcd = relative_direction(
                            rdir = a.get('r_dir'),
                            lat0 = rlat_,
                            lon0 = rlon_,
                            lat1 = lat,
                            lon1 = lon
                        )
                    else:
                        direc = ""
                        direcd = 0.
                    elevation, slant_range_dist = elevation_and_slant(distance, alt)
                    if abs(determined_time_offset) > 5 or USING_FILESYSTEM:
                        dt = 0
                    else:
                        dt = determined_time_offset
                    if source == 'ADS-B':
                        true_data_age = (
                            (seen_pos
                            + (dump1090_json_age[0] - abs(dt)))
                            - (process_time[0] + process_time2[2]) / 1000
                        )
                    else:
                        true_data_age = (
                            (seen_pos
                            + (dump1090_json_age[1] - abs(dt)))
                            - (process_time[0] + process_time2[2]) / 1000
                        )
                    if not NOFILTER_MODE:
                        futlat, futlon = future_position(
                            lat,
                            lon,
                            gs,
                            track,
                            true_data_age,
                            a.get('track_rate', 0)
                        )
                    else:
                        futlat = futlon = None
                    if futlat is not None and futlon is not None:
                        futdis = greatcircle(rlat_, rlon_, futlat, futlon)
                        futlat = round(futlat, 6)
                        futlon = round(futlon, 6)
                    else:
                        futdis = None
                    emit_cat: str = a.get('category', "None")
                    emitter = category_description.get(emit_cat)
                    iso_code = getICAO(hex_).upper()
                    # Grab some stuff from readsb-generated jsons if we're not using
                    # our own database
                    if not DATABASE_CONNECTED:
                        if (registration := a.get('r')) is None:
                            registration = reg_lookup(hex_)
                        owner = a.get('ownOp')
                        adesc = a.get('desc')
                        atype = a.get('t')
                        if not atype:
                            atype = "None"
                        ayear = a.get('year')
                        if adesc and ayear:
                            adesc = f"{ayear} {adesc}"
                    else:
                        owner = adesc = ayear = None
                        atype = "None"
                        registration = reg_lookup(hex_)

                    # see if we can lookup who runs this plane
                    if (
                        not emit_cat.upper().startswith('C') # ignore ground vehicles that aren't aircraft
                        and (operator_result := operator_lookup(flight)) is not None
                    ):
                        if not (operator := operator_result['Company']):
                            operator = None
                        if not (telephony := operator_result['Telephony']):
                            telephony = None
                        if not (op_friend := operator_result['FriendlyName']):
                            op_friend = None
                    else:
                        operator = None
                        telephony = None
                        op_friend = None
                    if (
                        flight is None
                        or flight == "        " # when dump1090 reports an empty callsign, it's 8 spaces
                        or (flight.strip() == "VFR"
                            and priority_value < 4
                        ) # this usually occurs over UAT
                    ):
                        # fallback to registration, then ICAO hex
                        if registration is not None:
                            flight = registration
                        else:
                            flight = hex_
                    else:
                        flight = flight.strip() # callsigns have ending whitespace; we need to remove for polling the API

                    if (
                        (not NOFILTER_MODE and not really_far)
                        or real_far_exclusion_bypass
                        or NOFILTER_MODE
                    ):
                        append_to_relevant_planes = True
                        flyby_tracker(hex_)
                        flyby = flyby_extractor(hex_)
                    else: # do not append really far planes when operating normally
                        append_to_relevant_planes = False
                        flyby = 0

                    loop_packet = {
                        "ID": hex_,
                        "Flight": flight,
                        "Country": iso_code,
                        "Altitude": alt,
                        "Speed": gs,
                        "Distance": distance,
                        "Direction": direc,
                        "DirectionDegrees": direcd,
                        "Latitude": lat,
                        "Longitude": lon,
                        "Track": track,
                        "VertSpeed": vs,
                        "RSSI": rssi,
                        "Elevation": elevation,
                        "SlantRange": slant_range_dist,
                        "Operator": operator,
                        "Telephony": telephony,
                        "OperatorAKA": op_friend,
                        "Owner": owner,
                        "AircraftDesc": adesc,
                        "ICAOType": atype,
                        "CategoryDesc": emitter,
                        "TrackingFlag": "None",
                        "Registration": registration,
                        "Squawk": squawk,
                        "Priority": priority_value,
                        "Source": source,
                        "OnGround": is_on_ground,
                        "Distressed": is_distressed,
                        "NavigationAccuracy": nac_p,
                        "ApproachRate": 0.0, # this is not calculated in this loop, check below
                        "FutureLatitude": futlat,
                        "FutureLongitude": futlon,
                        "FutureDistance": futdis,
                        "Flyby": flyby,
                        "Staleness": round(true_data_age, 3),
                        "Timestamp": time.monotonic() if not NOFILTER_MODE else reference_time,
                    }

                    if DATABASE_CONNECTED:
                        database_data = database_lookup(hex_)
                        arbitrated = data_arbitrator(loop_packet, database_data)
                        if append_to_relevant_planes:
                            planes.append(arbitrated)
                        if really_far:
                            farplanes.append(arbitrated)
                    else:
                        if append_to_relevant_planes:
                            planes.append(loop_packet)
                        if really_far:
                            farplanes.append(loop_packet)
        # end of the main loop
        planes.sort(key=lambda x: x['ID'])

        if farplanes:
            dispatcher.send(message=farplanes, signal=REALLY_FAR_PLANE, sender=main_loop_generator)
        else: # tell DistantDeterminator that there are no distant planes right now
            dispatcher.send(message=farplanes, signal=REALLY_FAR_PLANE2, sender=main_loop_generator)

        if not NOFILTER_MODE:
            # calculate approach rate for each plane based on previous data
            for plane in planes:
                try:
                    approach_rate_history = []
                    # note: higher indices indicate older data
                    sl_history = []
                    ts_history = []
                    for entry in relevant_planes_approach_rate_tracking:
                        for planeid in entry:
                            if planeid['ID'] == plane['ID']:
                                sl_history.append(planeid['SlantRange'])
                                ts_history.append(planeid['Timestamp'])
                                continue

                    if len(sl_history) <= 1 or len(ts_history) <= 1:
                        plane['ApproachRate'] == 0.0
                        continue

                    for i in range(len(sl_history) - 1):
                        approach_rate_interval = (
                            (sl_history[i + 1] - sl_history[i]) * 3600 /
                            (ts_history[i] - ts_history[i + 1])
                        )
                        approach_rate_history.append(approach_rate_interval)

                    if len(approach_rate_history) > 0:
                        plane['ApproachRate'] = round(
                            sum(approach_rate_history) / len(approach_rate_history), 3
                        )
                    else:
                        plane['ApproachRate'] = 0.0

                except (KeyError, IndexError): # shouldn't happen, but just in case
                    main_logger.debug("KeyError or IndexError in approach rate calculation")
                    plane['ApproachRate'] = 0.0
                    break

        if not ranges:
            max_range = 0
            avg_range = 0.
        else:
            max_range = round(max(ranges), 2)
            avg_range_ = round(
                math.sqrt(
                    sum(x**2 for x in ranges) / len(ranges)
                ), 2
            )
            avg_range = (
                avg_range_ if (avg_range_ / distance_multiplier < 1000)
                else (1000 * distance_multiplier)
            )

        current_max = general_stats['Max']
        max_to_copy = (
            current_max if (current_max / distance_multiplier < 1000)
            else (1000 * distance_multiplier)
        )
        if combined_feed:
            max_to_copy = 0
        elif max_range > current_max:
            max_to_copy = max_range

        current_stats = {"Tracking": total, "Range": max_range, "Average": avg_range, "Max": max_to_copy}

        return current_stats, planes

    def loop():
        """ Do the loop """
        global general_stats, relevant_planes, unique_planes_seen
        global process_time, dump1090_failures, process_time2, runtime_sizes
        global active_plane_display
        sequential_failures = 0 # if we don't get processed data, this increments and we can tell the data poller is in a bad state
        failures_delta = 0 # handle a mix of sequentual failures and normal failures
        sporadic_suppress = 0 # delay actually triggering the timeout
        sporadic_suppress_superlative = 3 # how long we can ignore timeouts
        while True:
            try:
                loop_start = time.perf_counter()
                dump1090_data = dump1090_heartbeat()
                if not DUMP1090_IS_AVAILABLE:
                    process_time[0] = 0. # doesn't make sense for there to be a process time in this case
                    process_time2[2] = 0.
                    runtime_sizes[0] = 0
                if dump1090_data is None:
                    general_stats = general_stats_zeroed
                    relevant_planes.clear()
                    relevant_planes_approach_rate_tracking.clear()
                    runtime_sizes[0] = 0
                    if DUMP1090_IS_AVAILABLE: raise TimeoutError
                start_time = time.perf_counter()
                if DUMP1090_IS_AVAILABLE:
                    if not NOFILTER_MODE and relevant_planes:
                        # store pertinent data needed for the selection algorithm before we get new data
                        last_data = []
                        for plane in relevant_planes:
                            last_data.append(
                                {
                                    'ID': plane.get('ID'),
                                    'SlantRange': plane.get('SlantRange'),
                                    'Timestamp': plane.get('Timestamp')
                                }
                            )
                        relevant_planes_approach_rate_tracking.appendleft(last_data)
                    else:
                        relevant_planes_approach_rate_tracking.clear()
                    general_stats, relevant_planes = dump1090_loop(dump1090_data)
                    sequential_failures = 0 # reset to 0 when there is data
                    sporadic_suppress = 0
                process_time[1] = round((time.perf_counter() - start_time)*1000, 3)

            except TimeoutError:
                sporadic_suppress += 1
                if sporadic_suppress <= sporadic_suppress_superlative:
                    main_logger.debug(
                        f"Encountered a {dump1090} timeout, suppressing up to "
                        f"{sporadic_suppress_superlative - sporadic_suppress + 1} more time(s)..."
                    )
                    print(f"\x1b[0m\x1b[0;30;47m*** Encountered a brief {dump1090} timeout, trying "
                          f"{sporadic_suppress_superlative - sporadic_suppress + 1} more time(s)...\x1b[0m")
                    time.sleep(5)
                    continue

                dump1090_failures += 1
                sequential_failures += 1
                failures_delta += 1

                # handling when `runtime_accumulators_reset()` decrements the failure count
                # and we need to keep `failures_delta` in sync with it
                if (
                    dump1090_failures < failures_delta
                    and watchdog_triggers == 0
                    and failures_delta > 0
                ):
                    failures_delta = dump1090_failures

                if active_plane_display:
                    active_plane_display = False
                if INTERACTIVE:
                    cls()
                    print(f"FlightGazer: {dump1090} service timed out. This is occurrence {dump1090_failures}.")
                    if USING_FILESYSTEM:
                        print(f"Is the {dump1090} service down?")
                    else:
                        print("Is the network connection stable?")
                        if FASTER_REFRESH:
                            print("FASTER_REFRESH is enabled. If this message keeps appearing, you might need to disable it.")

                # when determining when to kick the watchdog, `failures_delta` is kept in
                # lockstep with `dump1090_failures`, however...
                if failures_delta % dump1090_failures_to_watchdog_trigger == 0:
                    sequential_failures = 0
                    sporadic_suppress = 0
                    main_logger.error(f"{dump1090} service has failed too many times ({dump1090_failures_to_watchdog_trigger}).")
                    dispatcher.send(message='', signal=KICK_DUMP1090_WATCHDOG, sender=main_loop_generator)
                else:
                    main_logger.warning(f"{dump1090} service timed out. This is occurrence {dump1090_failures}.")

                if sequential_failures > (dump1090_failures_to_watchdog_trigger // 3):
                    if USING_FILESYSTEM:
                        main_logger.error(f"{dump1090} keeps failing to connect. The local service may be down.")
                    else:
                        main_logger.error(f"{dump1090} keeps failing to connect. The network connection may be down.")
                    sequential_failures = 0
                    sporadic_suppress = 0
                    failures_delta = 0
                    # ...if this block gets triggered, then we reset `failures_delta` to make sure the normal
                    # timeout logic block above doesn't trigger early
                    # example scenario: (assuming `dump1090_failures_to_watchdog_trigger` = 20)
                    # `dump1090_failures` = 39 (when this block runs), watchdog does its thing and completes,
                    # another timeout occurs, `dump1090_failures` = 40 % 20 == 0 -> watchdog triggered by the above block.
                    # What using `failures_delta` does: assume above scenario, now the above block should trigger at 59 instead
                    dispatcher.send(message='', signal=KICK_DUMP1090_WATCHDOG, sender=main_loop_generator)

                time.sleep(10)
                continue

            except Exception as e:
                dump1090_failures += 1
                sequential_failures += 1
                failures_delta += 1
                cls()
                if sequential_failures > 3:
                    sequential_failures = 0
                    dispatcher.send(message='', signal=KICK_DUMP1090_WATCHDOG, sender=main_loop_generator) # break out
                print(f"FlightGazer: LOOP thread caught an exception. ({e}) Trying again...")
                main_logger.exception(f"LOOP thread caught an exception. ({e}) Trying again...")
                time.sleep(LOOP_INTERVAL * 3)
                print("If this continues, please shutdown FlightGazer and report this error (with the logs) to the developer.")
                time.sleep(LOOP_INTERVAL * 2)
                continue

            else:
                # Wake up `AirplaneParser` to continue the work chain
                # This also signals to `synchronizer` that this loop processing was successful
                dispatcher.send(message='', signal=DATA_UPDATED, sender=main_loop_generator)

                """ Our main loop polling time with adjustment based on how long it took to do the work
                in order to reduce drift; all other threads that are dependent on this data
                work in lockstep with this sleep interval, making this our orchestrator/internal tick generator. """
                lockstep = LOOP_INTERVAL - (time.perf_counter() - loop_start) + lockstep_corrector
                if (LOOP_INTERVAL * 0.5) < lockstep < (LOOP_INTERVAL * 1.5): # make sure we're calculating realistic times
                    time.sleep(lockstep)
                else:
                    time.sleep(LOOP_INTERVAL)

    # Enter here
    loop()

class AirplaneParser:
    """ When there are planes in `relevant_planes`, continuously parses plane list, selects an active plane (the algorithm),
    extracts the info of the relevant plane into `focus_plane_stats`, then triggers API fetcher.
    Additionally, this is where `PrintToConsole` is called from.
    This thread is awoken every time `main_loop_generator.dump1090_loop()` updates data. This is the crux of FlightGazer's operation. """
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        register_signal_handler(self.loop, self.plane_selector, signal=DATA_UPDATED, sender=main_loop_generator)
        register_signal_handler(self.loop, self.end_thread, signal=END_THREADS, sender=sigterm_handler)
        self._last_plane_count: int = 0
        """ Count of planes in `relevant_planes` from the previous loop """
        self.plane_count_avg: float = 0. # average amount of planes tracked when `focus_plane_iter` > 0
        self.algorithm_active_time_avg: float = 0. # average duration the algorithm is in an active state before it resets
        self._plane_counts = deque(maxlen=int(1800 / LOOP_INTERVAL)) # track current plane count, per loop, up to 30 minutes
        self._active_loop_count = deque(maxlen=50) # duration of this algorithm's activity, per instance
        self._range_too_large = False
        self._PIA_latch = False
        self._distressed_latch = False # latches until there are no more planes to track
        self.timetolive_dict: dict = {}
        """ Internal dictionary that tracks planes in the area and assigns a set duration of focus time.
        Each key is the hex ID and each value is a list with index 0 being the current tracking duration
        and index 1 being the TTL value. Ex: `{'a00002': [67, 98], 'abcdef': [24, 42], ...}` """
        self._override_time: int = 0
        self.run_loop()

    def plane_selector(self, message):
        """ Select a plane! """
        """ Fear the mutation of all these globals! """
        global focus_plane, focus_plane_stats, focus_plane_iter
        global focus_plane_ids_scratch, focus_plane_ids_discard, FOLLOW_THIS_AIRCRAFT_SPOTTED
        global process_time, selection_events, selection_override
        global high_priority_events, plane_load, range_too_large, tracking_distress_call
        global algorithm_daily_runtime
        global focus_plane_infocus, focus_plane_TTL
        start_time = time.perf_counter()
        relevant_planes_local_copy = relevant_planes.copy()
        plane_count = len(relevant_planes_local_copy)
        get_plane_list: list = []
        """ List of all plane ID's in this loop """
        focus_plane_i: str = ""
        """ The current focus plane when this loop started,
        what will become the previously selected plane """
        override_plane: bool = False
        """ True when we skip the normal selection process """
        follow_flag: bool = False
        """ Internal flag to indicate a plane is within the `high_priority_dome` """
        high_priority_dome: float = 0.4 * distance_multiplier
        override_init: bool = selection_override
        range_buffer = RANGE #- (0.01 * distance_multiplier)
        override_time_limit = 180 // LOOP_INTERVAL # 3 minutes

        def select() -> str:
            """ Our main plane selection algorithm. """
            """ tl;dr this code is cooked, bro. Must've been an Italian in a past life with how much spaghetti is in here.

            Programmer's Notes: [v.11.0.0] Actually, this section improved a lot from what was here before. Almost like unbaking a burnt cake.
            There was a huge docstring here, it now lives in the docstring-compendium file in the docs folder of this project. """
            global focus_plane_ids_discard, focus_plane_ids_scratch
            def prioritizer(available_ids: list | set) -> str:
                """ Select based on a weighted score derived from closest line-of-sight and approach rate.
                `available_ids` is only used as a fallback when this cannot pick a plane. """
                hexes = []
                approach_rates = []
                LOS_vals = []
                weighted_vals = []
                # make sure these two add to 1
                LOS_weight = 0.6
                appr_weight = 0.4
                for entry in relevant_planes_local_copy:
                    hexes.append(entry['ID'])
                    approach_rates.append(entry['ApproachRate'])
                    LOS_vals.append(entry['SlantRange'])
                appr_max = max(approach_rates)
                appr_min = min(approach_rates)
                appr_rng = appr_max - appr_min
                LOS_max = max(LOS_vals)
                LOS_min = min(LOS_vals)
                LOS_rng = LOS_max - LOS_min
                for i, val in enumerate(approach_rates):
                    if appr_rng > 0:
                        # scales between -1 and 1 to influence the selector at the end
                        # to avoid negative approach rates.
                        # "fixes" the case when the scratchpad is cleared and we start
                        # selecting planes again and the selector algorithm picks a plane that's
                        # just about to leave the area not dropped by the position estimator culling
                        approach_rates[i] = (-1 + (2 * (val - appr_min) / appr_rng)) * appr_weight
                    else:
                        approach_rates[i] = 0
                for i, val in enumerate(LOS_vals):
                    if LOS_rng > 0:
                        # closer to the site has a higher priority, so we invert this
                        LOS_vals[i] = (1 - ((val - LOS_min) / LOS_rng)) * LOS_weight
                    else:
                        LOS_vals[i] = 0
                for i, val in enumerate(LOS_vals):
                    try:
                        weighted_vals.append(round(val + approach_rates[i], 3))
                    except IndexError:
                        weighted_vals.append(val)
                # range for weighted values = [-`appr_weight`, 1]
                w = dict(zip(hexes, weighted_vals))
                weights = dict(sorted(w.items(), key=lambda x: x[1], reverse=True))

                for plane, weight in weights.items():
                    if (
                        plane != focus_plane_i # don't pick the previous plane
                        and plane not in focus_plane_ids_discard # don't pick anything we've already seen
                    ):
                        # main_logger.debug(f'Picked {plane} | weights: {weights}')
                        return plane # first result that works

                # fallback: just return a random one
                if len(available_ids) > 0:
                    return random.choice(list(available_ids))
                else:
                    return ''

            focus_plane_ids_discard.add(focus_plane_i) # add previously assigned focus plane to scratchpad of planes to ignore
            for entry in relevant_planes_local_copy:
                # for distressed aircraft or the FOLLOW_THIS_AIRCRAFT, this tends to discard them first
                if entry['FutureDistance'] and entry['FutureDistance'] > range_buffer:
                    focus_plane_ids_discard.add(entry['ID'])
                    if not (entry['Distressed'] or entry['ID'] == FOLLOW_THIS_AIRCRAFT):
                        main_logger.debug(
                            f"Detected aircraft \'{entry['Flight']}\' ({entry['ID']}) leaving area "
                            f"(Est. next distance: {entry['FutureDistance']:.4f}) "
                            "when we needed to select a new focus plane."
                        )
            discard_list = list(focus_plane_ids_discard)
            for id in discard_list: # remove all previously focused planes from the global list
                focus_plane_ids_scratch.discard(id)
            scratch_list = list(focus_plane_ids_scratch)
            if len(scratch_list) > 0:
                focus_plane_ = prioritizer(scratch_list)
            else:
                focus_plane_ids_discard.clear() # reset this set so that we can start cycling though planes again
                whatever_else = set(get_plane_list)
                whatever_else.discard(focus_plane_i)
                focus_plane_ = prioritizer(whatever_else) # recall, this tries to avoid any plane leaving the area

            return focus_plane_

        def update_ttl(fp: str) -> None:
            """ Update the time to live value for the selected focus plane.
            The crux of how this algorithm works. """
            if not fp:
                return
            if not (fp_times := self.timetolive_dict.get(f'{fp}')):
                return
            if plane_count <= 2:
                fp_times[1] = fp_times[0] + plane_latch_times[0]
            elif plane_count == 3:
                fp_times[1] = fp_times[0] + plane_latch_times[1]
            elif plane_count > 3:
                fp_times[1] = fp_times[0] + plane_latch_times[2]
            self.timetolive_dict[f'{fp}'] = fp_times

        focus_plane_i = focus_plane # get previously assigned focus plane into this loop's copy

        if not NOFILTER_MODE:
            if plane_count > 0:
                # our initial pre-filter
                focus_plane_ids_scratch.clear()
                PIA_this_poll = False
                for entry in relevant_planes_local_copy:
                    get_plane_list.append(entry['ID']) # current planes in this loop
                    focus_plane_ids_scratch.add(entry['ID']) # add the above to the global set (rebuilds each loop)
                    if (
                        0 < entry['SlantRange'] <= high_priority_dome
                        and entry['Altitude'] != 0
                        and self._override_time <= override_time_limit
                    ): # there is a plane inside this dome
                        override_plane = True # no need for an else statement, `override_plane` is reset to False every loop
                        self._override_time += 1
                    if entry['ID'] == FOLLOW_THIS_AIRCRAFT:
                        follow_flag = True
                        if FOLLOW_THIS_AIRCRAFT and not FOLLOW_THIS_AIRCRAFT_SPOTTED:
                            event_logger.info(f"Aircraft \'{FOLLOW_THIS_AIRCRAFT}\' first detected by FlightGazer today.")
                            freeze_frame_packet(entry, show_distance=True)
                            FOLLOW_THIS_AIRCRAFT_SPOTTED = True
                    if entry['Distressed']:
                        if not self._distressed_latch:
                            self._distressed_latch = True # note, this latch will only reset once there are no more planes
                            tracking_distress_call = entry['ID']
                            escalated = False
                            match entry['Squawk']:
                                case "7500":
                                    squawkdesc = "Aircraft Hijacking"
                                    escalated = True
                                case "7600":
                                    squawkdesc = "Radio Failure"
                                case "7700":
                                    squawkdesc = "General Emergency"
                                case _:
                                    squawkdesc = ""
                            event_str = (
                                f"Aircraft \'{entry['Flight']}\' ({tracking_distress_call}) "
                                "has been detected by your ADS-B site and declared an emergency. "
                                f"(Squawking {entry['Squawk']}, {squawkdesc})"
                            )
                            if not escalated:
                                event_logger.warning(event_str)
                            else:
                                event_logger.error(event_str)
                            freeze_frame_packet(entry, show_distance=True)
                    if entry['TrackingFlag'] == 'PIA' and not entry['OnGround']:
                        PIA_this_poll = True
                        if not self._PIA_latch:
                            self._PIA_latch = True
                            event_logger.info(
                                f"Very rare event! Tracking PIA aircraft \'{entry['Flight']}\' "
                                f"(ID: {entry['ID']}, aircraft type: {entry['CategoryDesc']})"
                            )
                    # update the TTL dict for any new planes (important)
                    _ = self.timetolive_dict.setdefault(entry['ID'], [0, 0])

                if not PIA_this_poll and self._PIA_latch:
                    self._PIA_latch = False

                focus_plane_iter += 1
                if focus_plane_iter > 1:
                    algorithm_daily_runtime += LOOP_INTERVAL
                if (follow_flag or self._distressed_latch) and plane_count > 1:
                    self._plane_counts.append(plane_count - 1) # don't count the exceptions that override tracking
                else:
                    self._plane_counts.append(plane_count)

                # if this block of code is awoken, get the first plane from this loop's copy and declare it our focus plane
                if not focus_plane_i:
                    # check for any planes doing a "glancing" approach;
                    # if a plane is detected at the edge of the tracking area but its next position is calculated to
                    # leave the area (essentially a tangential trajectory at our RANGE edge), we don't bother tracking
                    # it whatsoever and save the effort of polling the API and switching to the aircraft display for a few seconds.
                    # The result is still shown in the Interactive display, however.
                    for entry in relevant_planes_local_copy:
                        # get the first plane that will for certain remain in the area
                        if entry['FutureDistance'] and entry['FutureDistance'] < range_buffer:
                            focus_plane = entry['ID']
                            update_ttl(focus_plane)
                            break
                        # idk how these features still worked before doing this, but lmao
                        if follow_flag or self._distressed_latch:
                            focus_plane = entry['ID']
                            update_ttl(focus_plane)
                            break
                    else:
                        focus_plane = ''
                        main_logger.debug("Focus loop started, but no aircraft were predicted to remain inside area on next refresh.")

                # For the case when the last focus plane leaves the area and new planes appear on this refresh.
                # Always works even if there's one plane left in the area.
                # Note this will never run if the above block executed, except when encountering a "glancing" approach;
                # in that case, the `select()` function has logic to handle this (removes that kind of plane)
                if focus_plane and focus_plane not in get_plane_list:
                    focus_plane = select()
                    update_ttl(focus_plane)

                if plane_count > 1:
                    focus_plane_times_i = self.timetolive_dict.get(f'{focus_plane_i}')
                    if not override_plane:
                        if not focus_plane_times_i:
                            focus_plane = select()
                            update_ttl(focus_plane)
                        # the -1 at the end causes this to run *at* the TTL value, not after
                        elif focus_plane_times_i[0] >= focus_plane_times_i[1] - 1:
                            update_ttl(focus_plane_i)
                            focus_plane = select()
                            if focus_plane != focus_plane_i and focus_plane:
                                update_ttl(focus_plane)

                    else:
                        relevant_planes_local_copy.sort(key=lambda x: x['SlantRange'], reverse=False) # sort by slant range
                        for plane in relevant_planes_local_copy:
                            focus_plane = plane['ID'] # pick the first one
                            update_ttl(focus_plane)
                            break

                # finally, extract the plane stats to `focus_plane_stats` for use elsewhere
                # and update the infocus time
                if focus_plane:
                    focus_plane_times = self.timetolive_dict.get(f'{focus_plane}')
                    focus_plane_times[0] += 1
                    focus_plane_infocus = focus_plane_times[0]
                    focus_plane_TTL = focus_plane_times[1]
                    self.timetolive_dict[f'{focus_plane}'] = focus_plane_times
                    for entry in relevant_planes_local_copy: # find our focus plane in `relevant_planes`
                        if entry and focus_plane == entry.get('ID', ''):
                            focus_plane_stats = entry
                            selection_override = override_plane
                            break
                    else:
                        main_logger.error("Failed to extract aircraft info!")
                else:
                    if plane_count == 1:
                        entry = relevant_planes_local_copy[0]
                        main_logger.debug(f"No plane available to select. \'{entry['Flight']}\' ({entry['ID']}) did not meet any valid criteria.")
                        main_logger.debug(f"POS: {entry['Distance']}, Est POS: {entry['FutureDistance']}, SPD: {entry['Speed']}, "
                                          f"TRK: {entry['Track']}, A-RATE: {entry['ApproachRate']}, ALT: {entry['Altitude']}")
                    else:
                        main_logger.debug(f"No plane available to select ({plane_count} did not meet any valid criteria)")
                self._last_plane_count = plane_count
                if override_plane != override_init:
                    if not override_init:
                        if VERBOSE_MODE:
                            main_logger.debug("High-priority aircraft flyby triggered by"
                                            f" \'{focus_plane_stats['Flight']}\' ({focus_plane})")
                            high_priority_events += 1
                        elif not VERBOSE_MODE and plane_count > 1:
                            main_logger.info("High-priority aircraft override triggered by"
                                            f" \'{focus_plane_stats['Flight']}\' ({focus_plane})")
                            high_priority_events += 1
                    else:
                        main_logger.debug("High-priority aircraft override event completed.")

                # if this thread changed the focus plane, fire up the API fetcher
                if focus_plane_i != focus_plane and focus_plane:
                    selection_events += 1
                    dispatcher.send(message=focus_plane, signal=PLANE_SELECTED, sender=AirplaneParser.plane_selector)
                    if VERBOSE_MODE:
                        print('\a', end='') # ring the bell just to drive the user crazy (if the terminal supports it)

                # do some analysis on how the algorithm is handling the traffic in the area
                # these cutoff values/criteria may be adjusted in future updates, who knows
                self.plane_count_avg = sum(self._plane_counts) / len(self._plane_counts)
                plane_load[0] = self.plane_count_avg
                iter_time = focus_plane_iter * LOOP_INTERVAL
                warn_reason = ''
                if self.plane_count_avg >= 8 and iter_time > 30:
                    warn_reason = f'Too many aircraft in area (Average: {self.plane_count_avg:.2f})'
                elif self.plane_count_avg > 5 and iter_time > 240:
                    warn_reason = f'Very high short-term traffic (Average: {self.plane_count_avg:.2f} aircraft) over 4 minutes'
                elif self.plane_count_avg > 2.9 and iter_time > 600:
                    # short-term; traffic-based over 10 min
                    warn_reason = f'High short-term traffic (Average: {self.plane_count_avg:.2f} aircraft) over 10 minutes'
                if self.algorithm_active_time_avg * LOOP_INTERVAL > 720 and len(self._active_loop_count) > 5:
                    # long-term; algorithm is kept working for 12 minutes or more on average
                    warn_reason = f'Constant long-term usage ({self.algorithm_active_time_avg:.1f} sec)'
                if (
                    iter_time > 1800
                    and not follow_flag
                    and not self._distressed_latch
                    and not really_really_active_adsb_site
                    and self.plane_count_avg > 2
                ):
                    warn_reason = f'Tracking for longer than 30 minutes (Average: {self.plane_count_avg:.2f} aircraft)'
                if not self._range_too_large and warn_reason:
                    main_logger.warning("************************************************************")
                    main_logger.warning(f"*** The desired focus region (<{RANGE:.2f}{distance_unit}, "
                                        f"<{HEIGHT_LIMIT:.2f}{altitude_unit})")
                    main_logger.warning("might be too large for the aircraft activity in your area. ***")
                    main_logger.warning(f"Reason: {warn_reason}")
                    main_logger.warning("************************************************************")
                    main_logger.info(">>> Consider reducing RANGE, HEIGHT_LIMIT, and/or LOCATION_TIMEOUT, and/or enabling the NO_GROUND_TRACKING setting.")
                    self._range_too_large = True
                    range_too_large = self._range_too_large

            else: # when there are no planes
                if focus_plane_iter > 0:# clean-up variables
                    # don't count algorithm times >30 minutes
                    # (for cases when `follow_flag` or `is_distressed` is True)
                    if focus_plane_iter * LOOP_INTERVAL < 1800:
                        self._active_loop_count.append(focus_plane_iter)
                    else:
                        # super edge-case: tracking the FOLLOW_THIS_AIRCRAFT right at startup and tracking >30min
                        if len(self._active_loop_count) == 0:
                            self._active_loop_count.append(0)
                    self.algorithm_active_time_avg = sum(self._active_loop_count) / len(self._active_loop_count)
                    plane_load[1] = self.algorithm_active_time_avg * LOOP_INTERVAL
                    self._PIA_latch = False
                    focus_plane = ""
                    focus_plane_iter = 0
                    focus_plane_stats.clear()
                    focus_plane_infocus = 0
                    focus_plane_TTL = 0
                    self._override_time = 0
                    focus_plane_ids_scratch.clear()
                    focus_plane_ids_discard.clear()
                    selection_override = False
                    operator_lookup.cache_clear()
                    database_lookup.cache_clear()
                    self.timetolive_dict.clear()

                    self._last_plane_count = 0
                    if self._distressed_latch:
                        event_logger.info("No longer detecting aircraft emergency (hopefully everyone involved is safe).")
                        tracking_distress_call = ''
                    self._distressed_latch = False # always reset once there are no more planes

        process_time[1] = round(process_time[1] + (time.perf_counter() - start_time)*1000, 3)

        # this triggers the DisplayFeeder and PrintToConsole
        dispatcher.send(message='', signal=PLANE_SELECTOR_DONE, sender=AirplaneParser.plane_selector)

    def run_loop(self):
        def keep_alive():
            self.loop.call_later(1, keep_alive)
        keep_alive()
        self.loop.run_forever()

    def end_thread(self, message):
        self.loop.stop()

class APIFetcher:
    """ Gets us plane information via the FlightAware API. """
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        register_signal_handler(self.loop, self.get_API_results, signal=PLANE_SELECTED, sender=AirplaneParser.plane_selector)
        register_signal_handler(self.loop, self.get_API_results, signal=FORCE_REFRESH_API, sender=extract_API_results)
        register_signal_handler(self.loop, self.get_API_results, signal=FORCE_REFRESH_API, sender=API_Scheduler)
        register_signal_handler(self.loop, self.end_thread, signal=END_THREADS, sender=sigterm_handler)
        self._error_tracking: int = 0
        self._error_spam_limit = 50
        self.run_loop()

    def get_API_results(self, message):
        """ The real meat and potatoes for this class. Will append a dict to `focus_plane_api_results`
        with any attempt to query the API, failures included. If the persistent API cache is available, queries will look
        at the cache first, and if not, will use the actual API for a result, then append the result to the cache. """
        """ API results to output table:

           --- API Result ---   |  O  |  D  |  oi  |  di  |  on  |  oc  |  dn  |  dc  |  t  |  ty  |  S  | --- Notes ---
        ___________________________________________|______|________________________________________|_______________________________
        Full                    |  X  |  X  |  X   |  X   |  X   |  X   |  X   |  X   |  X  |  X   |  0  |
        Chartered/location only |  X  |     |  X   |      |  X   |  X   |      |      |  X  |  X   |  0  |
        Coordinate origin only  |  X  |  m  |      |      |      |  X   |      |      |  X  |  X   |  0  | O = latitude coordinate, D = longitude coordinate
        No result/blocked plane |  m  |     |      |      |      |      |      |      |     |      |  1  | O = "N/A"
        Non HTTP-200 result     |     |     |      |      |      |      |      |      |     |      |  2  |
        Any other failure       |     |     |      |      |      |      |      |      |     |      |  3  |
        From persistent cache   |  X  |  X  |  X   |  X   |  X   |  X   |  X   |  X   |     |  X   |  4  |

        Key:
        O  = origin airport code
        D  = destination airport code
        oi = origin airport code (ICAO)
        di = destination airport code (ICAO)
        on = origin airport name
        oc = origin airport city/location
        dn = destination airport name
        dc = destination airport city/location
        t  = time flight took off or was first tracked
        ty = flight type
        S  = API_status value
        X  = Uses API result
        m  = Modifies/overloads the normal output
        """
        global process_time, focus_plane_api_results, api_hits
        global API_daily_limit_reached, estimated_api_cost, API_KEY, API_cost_limit_reached
        global api_db_performance, runtime_sizes, api_results_waiting
        if (
            API_KEY is None
            or not API_KEY
            or NOFILTER_MODE
            or api_limiter_reached()
        ):
            return
        focus_plane_stats_now = focus_plane_stats.copy()
        # get us our dates to narrow down how many results the API will give us
        date_now = datetime.datetime.now()
        time_delta_yesterday = date_now - datetime.timedelta(days=1)
        date_yesterday_iso = time_delta_yesterday.astimezone().replace(microsecond=0).isoformat()
        date_tomorrow = date_now + datetime.timedelta(days=1)
        date_tomorrow_iso = date_tomorrow.astimezone().replace(microsecond=0).isoformat()
        origin: str | None = None
        origin_icao: str | None = None
        destination: str | None = None
        destination_icao: str | None = None
        departure_time: datetime.datetime | None = None
        origin_city: str | None = None
        origin_name: str | None = None
        destination_city: str | None = None
        destination_name: str | None = None
        flight_type: str | None = None
        API_status = 0
        cache_result: dict | None = None
        identity: str | None = None
        is_diverted: bool = False
        diverted: dict = {}
        stale_age = FLYBY_STALENESS * 60 # seconds

        flight_name: str = focus_plane_stats_now.get('Flight', "")
        flight_reg: str | None = focus_plane_stats_now.get('Registration')

        # handle case when a callsign is one letter (seen in the US where a callsign is just 'N')
        # so we force an API lookup with a registration
        if len(flight_name) == 1 and flight_reg:
            flight_name = flight_reg

        # if for some reason there is no flight ID, don't bother trying to query the API
        if not flight_name or flight_name.startswith('~') or flight_name == '?': return

        # sometimes non-ICAO hex addresses will have a callsign, we filter those too
        if focus_plane_stats_now.get('ID', '~').startswith('~'): return

        # if the plane is on the ground, don't query the API either
        if focus_plane_stats_now.get('OnGround', True): return

        # check if we already have results
        reference_time = time.monotonic()
        for result in reversed(focus_plane_api_results):
            try:
                access_time_delta = reference_time - result['APIAccessed']
                last_status = result['Status']
                if result is not None and focus_plane == result['ID']: # cache hit...
                    if access_time_delta < stale_age and last_status <= 1:
                        api_hits[3] += 1
                        return # no need to query the API, API result is still valid
                    elif access_time_delta < 300 and last_status >= 2:
                        api_hits[3] += 1
                        return # only try to poll the API again after 5 minutes
                    else: # API result is stale, continue on
                        break
                elif result is None:
                    break
            except Exception: # if we bump into something else
                break

        # our API call limiters
        if API_DAILY_LIMIT is not None and (api_hits[0] + api_hits[2]) >= API_DAILY_LIMIT:
            if not API_daily_limit_reached:
                # send this message only once until the limit is reset
                main_logger.info(f"API daily limit ({API_DAILY_LIMIT}) reached. "
                                 "No more API calls will occur until the next day.")
                API_daily_limit_reached = True
            return

        # We use a 1 cent buffer just to account for any kind of calculation difference between
        # the actual API use and our running cost
        if (
            API_COST_LIMIT is not None
            and (api_usage_cost_baseline + estimated_api_cost)
            >= (API_COST_LIMIT - 0.01)
        ):
            main_logger.warning(f"API cost limit (${API_COST_LIMIT}) reached. Disabling API usage.")
            main_logger.info(f"Estimated cost today: ${estimated_api_cost:.2f}")
            API_cost_limit_reached = True
            return

        if 'enhanced_readout_wait_condition' in globals():
            with enhanced_readout_wait_condition:
                # main_logger.debug(f"Waiting for DisplayFeeder to finish, current ENHANCED_READOUT state: {ENHANCED_READOUT}")
                enhanced_readout_wait_condition.wait()
            # main_logger.debug(f"Wait complete, ENHANCED_READOUT: {ENHANCED_READOUT}")
        if ENHANCED_READOUT: return

        api_results_waiting = True
        # check if this flight exists in the long-term cache before actually hitting the API
        if API_cache_present:
            cache_result = api_cache.fetch(flight_name)
            if cache_result:
                origin = cache_result.get('Origin')
                identity = cache_result.get('Identity')
                origin_icao = cache_result.get('OriginICAO')
                destination = cache_result.get('Destination')
                destination_icao = cache_result.get('DestinationICAO')
                origin_city = cache_result.get('OriginCity')
                origin_name = cache_result.get('OriginName')
                destination_city = cache_result.get('DestinationCity')
                destination_name = cache_result.get('DestinationName')
                API_status = 4
                flight_type = "Airline"
            api_db_performance[0] = api_cache.queries
            api_db_performance[1] = api_cache.query_misses
            api_db_performance[2] = api_cache.errors
            api_db_performance[3] = api_cache.average_speed
            api_db_performance[4] = api_cache.last_access_speed
            api_db_performance[6] = api_cache.hits
            # substitute the last api response time with the cache
            # if API_status == 4:
            #     process_time[2] = api_cache.last_access_speed

        # === begin all the API-related stuff ===
        auth_header = {'x-apikey':API_KEY, 'Accept':"application/json; charset=UTF-8"}
        base_url = API_URL + f"flights/{flight_name}"
        params = {
            'start': date_yesterday_iso,
            'end': date_tomorrow_iso,
            'max_pages': 1
        }

        apiflights = []
        def search_to_index(input_list: list, key: str, search_str: str) -> int:
            """ Similar to `dict_lookup()` but just returns the index instead.
            If no result is found, returns `-1` """
            for index, entry in enumerate(input_list):
                if search_str in entry.get(key, ''):
                    return index
            else:
                return -1
        def format_api_data(flight: dict) -> dict:
            """ Formats each flight instance returned by the API into an
            internal form for use in other functions. Returns a dict with the keys:
            `origin`, `origin_icao`, `destination`, `destination_icao`, `origin_name`, `origin_city`,
            `destination_name`, `destination_city`, `departure_time`, `flight_status`. """
            origin: str | None = None
            origin_icao: str | None = None
            destination: str | None = None
            destination_icao: str | None = None
            origin_city: str | None = None
            origin_name: str | None = None
            destination_city: str | None = None
            destination_name: str | None = None
            departure_time: datetime.datetime | None = None
            flight_status = flight.get('status')
            identity = flight.get('ident')
            flight_type = flight.get('type')
            if flight['origin']:
                origin_icao = flight['origin'].get('code')
                # we optimally want the 3 letter airport codes
                # cascade through these keys until we have something
                origin = flight['origin'].get('code_lid')
                if origin is None:
                    origin = flight['origin'].get('code_iata')
                if origin is None:
                    # note: the `code` key will either use the ICAO or FAA LID code
                    origin = origin_icao

                # airport name, not always present if coordinate-based origin
                origin_name = flight['origin'].get('name')
                # origin city, almost always present even with coordinate-based origin
                origin_city = flight['origin'].get('city')

            # with position-only flights, the `destination` key will be None
            if flight['destination']:
                destination_icao = flight['destination'].get('code')
                destination = flight['destination'].get('code_lid')
                if destination is None:
                    destination = flight['destination'].get('code_iata')
                if destination is None:
                    destination = destination_icao

                destination_name = flight['destination'].get('name')
                destination_city = flight['destination'].get('city')

            if (depart_iso := flight.get('actual_off')):
                # API returns UTC time in the form of yyyy-mm-ddThh:mm:ssZ; need to format for .fromisoformat()
                departure_time = datetime.datetime.fromisoformat(depart_iso[:-1] + "+00:00")

            output = {
                'origin': origin,
                'origin_icao': origin_icao,
                'destination': destination,
                'destination_icao': destination_icao,
                'origin_name': origin_name,
                'origin_city': origin_city,
                'destination_name': destination_name,
                'destination_city': destination_city,
                'departure_time': departure_time,
                'identity': identity,
                'flight_type': flight_type,
                'status': flight_status
            }
            return output

        def flight_selector(flights: list) -> tuple[bool, dict, dict]:
            """ Given all the flights returned by the API, find the current
            flight, and while we're at it, use a heuristic
            to check if the current flight is a part of a diverted route.
            Returns a tuple:
            - a bool indicating if the current flight is part of
            a diversion
            - a dict with the keys `orig`, `dest`, `orig_div`, `dest_div`, `type` or {}
            - the dict of the current flight (see `format_api_data()` for these keys)
            """
            """
            [ origin airport ]
                    |
                    |-------- diverted to ------> [ diversion airport ]
                    |                                       |
                    |                                       |
            [ destination airport ] <---------------- diverted from
            """
            # find index of current flight
            current_index = search_to_index(flights, 'status', 'En Route')
            # find diversion if present
            diversion_index = search_to_index(flights, 'status', 'Diverted')
            orig = None
            orig_div = None
            dest = None
            dest_div = None
            div_type = None
            main_logger.debug(
                f"Got {len(flights)} entries, "
                f"current flight index: {current_index}, "
                f"diversion: {diversion_index}")
            if current_index < 0:
                return False, {}, {}

            en_route: dict = flights[current_index]
            if current_index >= 0 and diversion_index < 0:
                return False, {}, en_route

            orig_flight: dict = flights[diversion_index]
            div_flight = en_route
            # if current flight is en route following a diversion,
            # the destination airport is the diversion airport, not the true destination;
            # the current flight has "replaced" the previous, now declared "diverted" route
            # and has the same origin airport
            # ex: 'en route' = ABC -> GHI (current flight)
            #     'diverted' = ABC -> DEF (original flight)
            if (
                (diversion_index == current_index + 1)
                and (
                    orig_flight.get('origin_icao') == div_flight.get('origin_icao')
                )
                ):
                orig = orig_flight.get('origin_icao')
                dest = orig_flight.get('destination_icao')
                dest_div = div_flight.get('destination_icao')
                div_type = 'diverted_to'
                info = {
                    'orig': orig,
                    'dest': dest,
                    'orig_div': orig_div,
                    'dest_div': dest_div,
                    'type': div_type
                }
                return True, info, en_route
            # if the current flight is the flight to the original airport, then this is the
            # leg of the flight to the true destination
            # ex: 'en route' = GHI -> DEF (current flight)
            #     'arrived'  = ABC -> GHI (the diverted flight)
            #     'diverted' = ABC -> DEF (original planned flight)
            elif (
                (diversion_index == current_index + 2)
                and (
                    orig_flight.get('destination_icao') == div_flight.get('destination_icao')
                )):
                orig = orig_flight.get('origin_icao')
                dest = orig_flight.get('destination_icao')
                orig_div = div_flight.get('origin_icao')
                div_type = 'diverted_from'
                info = {
                    'orig': orig,
                    'orig_div': orig_div,
                    'dest': dest,
                    'dest_div': dest_div,
                    'type': div_type
                }
                return True, info, en_route
            else:
                return False, {}, en_route

        # now we actually fetch something from the API
        if not cache_result:
            try:
                start_time = time.perf_counter()
                response = api_session.get(base_url, headers=auth_header, params=params, timeout=5)
                process_time[2] = round((time.perf_counter() - start_time) * 1000, 3)
                runtime_sizes[2] += len(response.content)
                if response.status_code == 200: # check if service to the API call was valid
                    response_json = response.json()
                    # API reference -> https://www.flightaware.com/aeroapi/portal/documentation#get-/flights/-ident-
                    # https://www.flightaware.com/aeroapi/portal/resources
                    if response_json['flights']: # if no results (ex: invalid flight_id or plane is blocked from tracking) this key will be empty
                        api_hits[0] += 1
                        main_logger.debug(f"API call for \'{flight_name}\' successful. Took {process_time[2]}ms")
                        for flight in response_json['flights']:
                            apiflights.append(format_api_data(flight))

                        # API status checker
                        for flight in apiflights:
                            # check if current flight information exists before we do anything else
                            if "En Route" in flight.get('status', ''):
                                API_status = 0
                                break
                        # can happen for general aviation and we detected a new flight before the API does
                        # or a flight diverts back to the original airport
                        else:
                            api_hits[2] += 1
                            main_logger.debug(f"Could not find currently operating flight for \'{flight_name}\'. Took {process_time[2]}ms")
                            origin = "N/A"
                            API_status = 1

                    else:
                        api_hits[2] += 1
                        main_logger.debug(f"API call for \'{flight_name}\' returned no useful data. Took {process_time[2]}ms")
                        origin = "N/A"
                        API_status = 1
                else:
                    raise requests.exceptions.HTTPError(f"Received non-200 HTTP status, {response.status_code}") from None
            except requests.exceptions.HTTPError as e:
                api_hits[1] += 1
                API_status = 2
                if VERBOSE_MODE or (self._error_tracking < self._error_spam_limit and not VERBOSE_MODE):
                    main_logger.warning(f"API call for \'{flight_name}\' failed. {e}")
                self._error_tracking += 1
            except requests.exceptions.ConnectionError as e:
                api_hits[1] += 1
                API_status = 3
                if not VERBOSE_MODE:
                    if self._error_tracking < self._error_spam_limit:
                        main_logger.warning(f"API call for \'{flight_name}\' failed due to a connection error.")
                else:
                    main_logger.warning(f"API call for \'{flight_name}\' failed due to a connection error. [ {e} ]")
                self._error_tracking += 1
            except requests.exceptions.Timeout as e:
                api_hits[1] += 1
                API_status = 3
                if not VERBOSE_MODE:
                    if self._error_tracking < self._error_spam_limit:
                        main_logger.warning(f"API call for \'{flight_name}\' failed due to a connection timeout.")
                else:
                    main_logger.warning(f"API call for \'{flight_name}\' failed due to a connection timeout. [ {e} ]")
                self._error_tracking += 1
            except Exception as e:
                api_hits[1] += 1
                API_status = 3
                if self._error_tracking < self._error_spam_limit:
                    main_logger.exception(f"API call for \'{flight_name}\' failed or invalid.")
                self._error_tracking += 1

            if self._error_tracking == self._error_spam_limit:
                main_logger.error("*** API keeps failing! *** Please check the service or internet connection.")
                main_logger.info(">>> Suppressing further API warning messages.")

            # extract our results and do the diversion checking
            # why go through the hassle? to keep the API cache accurate (when used)
            if API_status == 0:
                is_diverted, diversion_info, current_flight = flight_selector(apiflights)
                # `identity`, `flight_type`, and `API_status` are handled in the main API fetcher above
                origin = current_flight.get('origin')
                origin_icao = current_flight.get('origin_icao')
                destination = current_flight.get('destination')
                destination_icao = current_flight.get('destination_icao')
                origin_city = current_flight.get('origin_city')
                origin_name = current_flight.get('origin_name')
                destination_city = current_flight.get('destination_city')
                destination_name = current_flight.get('destination_name')
                departure_time = current_flight.get('departure_time')
                identity = current_flight.get('identity')
                flight_type = current_flight.get('flight_type')
                if is_diverted:
                    diverted = diversion_info
                    divr_str: str = diversion_info.get('type', '')
                    div = []
                    div.append(f"Flight \'{flight_name}\' was ")
                    match divr_str:
                        case 'diverted_to':
                            div.append(divr_str.replace('_', ' '))
                            div.append(f" {diversion_info.get('dest_div', '')}, ")
                            div.append(f"originally headed to {diversion_info.get('dest', '')}, ")
                            div.append(f"from {diversion_info.get('orig', '')}")
                        case 'diverted_from':
                            div.append(divr_str.replace('_', ' '))
                            div.append(f" {diversion_info.get('orig_div', '')}, ")
                            div.append(f"originally from {diversion_info.get('orig', '')}, ")
                            div.append(f"now to its intended destination {diversion_info.get('dest', '')}")
                    main_logger.info("".join(div))

        # special case when the API returns a coordinate instead of an airport
        # format is: "L 000.00000 000.00000" (no leading zeros, ordered latitude longitude)
        if origin is not None and origin.startswith("L "):
            main_logger.info(f"Rare event! API returned a coordinate origin ({origin}, near {origin_city}) for \'{flight_name}\'.")
            orig_coord = origin[2:].split(" ")
            lat = float(orig_coord[0])
            lon = float(orig_coord[1])
            if lat >= 0: lat_str = "N"
            elif lat <0: lat_str = "S"
            if lon >= 0: lon_str = "E"
            elif lon <0: lon_str = "W"
            origin = f"{abs(lat):.1f}{lat_str}"
            # Exploit the fact that since we are looking at a position-only flight there will be no known destination beforehand.
            # We replace the destination with the longitude instead for space reasons (worst case string length: 5 lat, 6 lon)
            destination = f"{abs(lon):.1f}{lon_str}"

        api_results = {
            'ID': focus_plane_stats_now.get('ID'),
            'Flight': flight_name,
            'Identity': identity,
            'Origin': origin,
            'OriginICAO': origin_icao,
            'Destination': destination,
            'DestinationICAO': destination_icao,
            'OriginInfo': [origin_name, origin_city],
            'DestinationInfo': [destination_name, destination_city],
            'Departure': departure_time,
            'Type': flight_type,
            'Diverted': diverted,
            'Status': API_status,
            'APIAccessed': time.monotonic()
        }

        estimated_api_cost = API_COST_PER_CALL * (api_hits[0] + api_hits[2])
        focus_plane_api_results.append(api_results)
        api_results_waiting = False

        if API_cache_present and API_status == 0 and not is_diverted:
            api_cache.append(api_results)
            api_db_performance[2] = api_cache.errors
            api_db_performance[5] = api_cache.commits

    def run_loop(self):
        def keep_alive():
            self.loop.call_later(1, keep_alive)
        keep_alive()
        self.loop.run_forever()

    def end_thread(self, message):
        self.loop.stop()

class DisplayFeeder:
    """ Parses our global variables for our display driver. The display itself should be dumb; we do the processing here
    much like how `print_to_console()` displays its data. Additionally, the `ENHANCED_READOUT_AS_FALLBACK` mode is handled here. """
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        register_signal_handler(self.loop, self.data_packet, signal=PLANE_SELECTOR_DONE, sender=AirplaneParser.plane_selector)
        register_signal_handler(self.loop, self.end_thread, signal=END_THREADS, sender=sigterm_handler)
        self.run_loop()

    def data_packet(self, message):
        """ Every time `AirplaneParser.plane_selector` finishes, grab a copy of our global variables and convert them
        into a coalesed data packet for the Display. We also control scene switching here and which scene to display.
        Outputs three dicts, `idle_stats`, `idle_stats_2`, and `active_stats`.
        `idle_stats` = {'Flybys', 'Track', 'Range'}
        `idle_stats_2` = {'SunriseSunset', 'ReceiverStats', 'WX_1', 'WX_2'}
        `active_stats` = {'Callsign', 'Origin', 'Destination', 'FlightTime',
                          'Altitude', 'Speed', 'Distance', 'Country',
                          'Latitude', 'Longitude', 'Track', 'VertSpeed', 'RSSI',
                          'AircraftInfo', 'is_UAT'}
                       or {}.
        All values are formatted as strings, except for `is_UAT` which is a boolean. """
        global idle_data, idle_data_2, active_data, active_plane_display
        global ENHANCED_READOUT
        displayfeeder_start = time.perf_counter()
        filler_text = "---"

        def track_arrow(trk: int | float) -> str:
            """ Same routine as `main_loop_generator.relative_direction()`, just spits out arrows this time.
            (This runs under the assumption we're using the `fonts.extrasmall`, `fonts.smallest`, or
            `fonts.microscopic` fonts; don't use with other fonts!) """
            dirs = ['▲', '◥', '▶', '◢', '▼', '◣', '◀', '◤']
            ix = round(trk / (360. / len(dirs)))
            return dirs[ix % len(dirs)]

        def normalize(s: str) -> str:
            """ Removes excess whitespace and ensures everything is a single line """
            try:
                return " ".join(s.split()).strip()
            except Exception:
                return s

        # idle_stats
        total_flybys = "0"
        total_planes = "0"
        current_range = "0"
        if general_stats: # should always exist but just in case
            if LOCATION_IS_SET or NOFILTER_MODE:
                p_count = len(unique_planes_seen)
                if p_count <= 9999:
                    total_flybys = f"{p_count}"
                elif p_count > 9999:
                    total_flybys = "9999"
                else:
                    total_flybys = "0"
            else:
                total_flybys = "N/A"

            if DUMP1090_IS_AVAILABLE:
                if general_stats['Tracking'] > 999:
                    total_planes = ">999"
                else:
                    total_planes = f"{general_stats['Tracking']}"
            else:
                total_planes = "N/A"

            if DUMP1090_IS_AVAILABLE and LOCATION_IS_SET:
                r_now = general_stats['Range']
                if r_now >= 999.5:
                    current_range = ">999"
                elif 99.5 <= r_now < 999.5: # just get us the integer values
                    current_range = f"{r_now:.0f}"
                elif 9.95 <= r_now < 99.5:
                    current_range = f"{r_now:.1f}"
                elif 0 < r_now < 9.95:
                    current_range = f"{r_now:.2f}"
                elif r_now == 0:
                    current_range = "0"
                if combined_feed and r_now / distance_multiplier >= 300:
                    current_range = f"{(300 * distance_multiplier):.0f}*"
            else:
                current_range = "N/A"

        idle_stats = {
            'Flybys': total_flybys,
            'Track': total_planes,
            'Range': current_range,
        }

        # idle_stats_2 (clock center row)
        sunrise = ""
        sunset = ""
        receiver_string = ""
        rise_set = []
        recv_str = []
        range_stats_str = ""
        if sunset_sunrise['Sunrise'] is not None and sunset_sunrise['Sunset'] is not None:
            if CLOCK_24HR:
                sunrise = sunset_sunrise['Sunrise'].strftime("%H:%M")
                sunset = sunset_sunrise['Sunset'].strftime("%H:%M")
            else:
                # end goal example: 06:00AM -> 6:00a
                if (sunrise_1 := sunset_sunrise['Sunrise'].strftime("%I:%M%p")).startswith("0"):
                    sunrise = sunrise_1[1:-2] + sunrise_1[-2].lower()
                else:
                    sunrise = sunrise_1[:-2] + sunrise_1[-2].lower()
                if (sunset_1 := sunset_sunrise['Sunset'].strftime("%I:%M%p")).startswith("0"):
                    sunset = sunset_1[1:-2] + sunset_1[-2].lower()
                else:
                    sunset = sunset_1[:-2] + sunset_1[-2].lower()
        else:
            sunrise = "--:--"
            sunset = "--:--"

        rise_set.append("▲")
        rise_set.append(sunrise)
        rise_set.append(" ")
        rise_set.append("▼")
        rise_set.append(sunset)

        if DUMP1090_IS_AVAILABLE:
            # first section of receiver stats
            # "G____"
            recv_str.append("G")
            if receiver_stats['Gain'] is not None:
                recv_str.append(f"{receiver_stats['Gain']}".rjust(4))
            else:
                recv_str.append(filler_text.rjust(4))
            recv_str.append(" ")
            # second section of receiver stats
            # "N____"
            recv_str.append("N")
            if receiver_stats['Noise'] is not None:
                recv_str.append(f"{abs(receiver_stats['Noise'])}".rjust(4))
            else:
                recv_str.append(filler_text.rjust(4))
            recv_str.append(" ")
            # third section of receiver stats
            # "L__%" or "L---"
            # if airspy: "PF__" or "PF -"
            if not is_airspy:
                recv_str.append("L")
                if receiver_stats['Strong'] is not None:
                    strong_rounded = int(round(receiver_stats['Strong'], 0))
                    if strong_rounded >= 100:
                        recv_str.append("99%") # cap at 99%
                    else:
                        recv_str.append(f"{strong_rounded}%")
                else:
                    recv_str.append(filler_text)
            else:
                recv_str.append("PF")
                if receiver_stats['Strong'] is not None:
                    strong_rounded = int(round(receiver_stats['Strong'], 0))
                    if strong_rounded >= 100:
                        recv_str.append("99") # Airspy's preamble filter tops out at 60, but who knows
                    else:
                        recv_str.append(f"{strong_rounded}".rjust(2))
                else:
                    recv_str.append(" -")

            receiver_string = "".join(recv_str)
        else:
            # Shown when watchdog is triggered or there's no initial connection.
            # Also is the message shown when the final watchdog kick has happened
            # and FlightGazer needs to be restarted
            receiver_string = "NO ADS-B DATA!"

        # Range stats
        # Example: "Avg:67.9 Max:178"
        # Average: we get 4 characters for this readout
        a_now = general_stats['Average']
        if a_now >= 999.5:
            current_average = ">999"
        elif 99.5 <= a_now < 999.5: # just get us the integer values
            current_average = f"{a_now:.0f}"
        elif 9.95 <= a_now < 99.5:
            current_average = f"{a_now:.1f}"
        elif 0 < a_now < 9.95:
            current_average = f"{a_now:.2f}"
        elif a_now == 0:
            current_average = "0"
        # Max: just use integers, 3 characters
        max_now = general_stats['Max']
        if max_now >= 999.5:
            current_max = ">1k"
        else:
            current_max = f"{round(max_now, 0):.0f}"

        range_stats_str = "Avg:" + current_average + " Max:" + current_max.rjust(2)

        if WX_API_data:
            # Current conditions (temp, prevailing weather, wind dir + speed)
            # Example: "47.3° OVRC ▼9 "
            if (temp_ := WX_API_data.get('temp')) is not None:
                temp_now = f'{round(temp_, 1):.1f}'
            else:
                temp_now = "---"
            cond_str: str = WX_API_data.get('condition')
            if (wind_ := WX_API_data.get('wind_speed')) is not None:
                wind_now = f'{round(wind_, 0):.0f}'
            else:
                wind_now = "--"
            if (wind_d_ := WX_API_data.get('wind_dir')):
                wind_dir = track_arrow(wind_d_)
            else:
                wind_dir = " "
            wx1_str = f"{temp_now.rjust(4)}° {cond_str.rjust(4)} {wind_dir}{wind_now.ljust(2)}"

            # Extended observations (dew point, visibility, ceiling)
            # Example: "D43° V4.5 C1000"
            if (dew_p_ := WX_API_data.get('dew_point')) is not None:
                dew_point_now = f'{round(dew_p_, 0):.0f}'
            else:
                dew_point_now = "--"
            # limit characters after the 'V' to 3
            if (vis_ := WX_API_data.get('visibility')) is not None:
                if (UNITS_WX == 2 or UNITS_WX == 0) and vis_ > 6:
                    vis_str = "6+"
                elif UNITS_WX == 1 and round(vis_, 1) == 10:
                    vis_str = "10+"
                else:
                    vis_str = f'{round(vis_, 1)}'
            else:
                vis_str = "---"
            # limit characters after the 'C' to 4
            if (ceil_ := WX_API_data.get('ceiling')) is not None:
                if ceil_ >= 10000:
                    ceil_str = "10k+"
                else:
                    ceil_str = f'{round(ceil_ / 100, 0):.0f}00' # ex: 1984 -> 20.0 -> '2000'
            else:
                ceil_str = "---"
            wx2_str = f"D{dew_point_now}° V{vis_str.ljust(3)} C{ceil_str}"
        else:
            wx1_str = wx2_str = "NO WEATHER DATA"

        idle_stats_2 = {
            'SunriseSunset': "".join(rise_set),
            'ReceiverStats': receiver_string,
            'WX_1': wx1_str,
            'WX_2': wx2_str,
            'RangeStats': range_stats_str,
            }

        # active_stats
        active_stats = {}
        if focus_plane and focus_plane_stats:
            flight_name = f"{focus_plane_stats['Flight']}"
            if focus_plane_stats['Distressed']:
                flight_name = "!" + flight_name
            if focus_plane == FOLLOW_THIS_AIRCRAFT:
                flight_name = flight_name + "*"
            # flight name readout is limited to 8 characters
            if len(flight_name) > 8:
                if flight_name.endswith("*"):
                    flight_name = flight_name[:7] + "*."
                else:
                    flight_name = flight_name[:8] + "."
            iso = f"{focus_plane_stats['Country']}"
            # speed readout is limited to 4 characters;
            # if speed >= 100, truncate to just the integers
            s_now = focus_plane_stats['Speed']
            if s_now >= 99.5 or s_now == 0:
                gs = f"{s_now:.0f}"
            elif 0 < s_now < 99.5:
                gs = f"{s_now:.1f}"
            else:
                gs = "0"
            # do some checking for the altitude when an aircraft is on the ground
            alt_i = focus_plane_stats['Altitude']
            if alt_i == 0 and focus_plane_stats['OnGround']:
                alt = "GRND"
            else:
                alt = f"{alt_i:.0f}"
            # distance readout is limited to 5 characters (2 direction, 3 value);
            # if distance >= 10, just get us the integers
            if LOCATION_IS_SET:
                d_now = focus_plane_stats['Distance']
                if 0 <= d_now < 0.095:
                    dist = f"{d_now:.2f}"[1:] # no leading zero
                elif 0.095 <= d_now < 9.95:
                    dist = f"{d_now:.1f}"
                elif 9.95 <= d_now < 999.5:
                    dist = f"{d_now:.0f}"
                elif d_now >= 999.5:
                    dist = "999"
                else: dist = "0"
                distance = focus_plane_stats['Direction'] + dist
            else:
                distance = "-----"
            # do our coordinate formatting
            if (lat_i := focus_plane_stats['Latitude']) >= 0:
                lat_str = "N"
            elif lat_i < 0:
                lat_str = "S"
            if (lon_i := focus_plane_stats['Longitude']) >= 0:
                lon_str = "E"
            elif lon_i < 0:
                lon_str = "W"
            lat = f"{abs(lat_i):.3f}{lat_str}"
            lon = f"{abs(lon_i):.3f}{lon_str}"
            # track indicator
            trkstr = ['T']
            trkstr.append(track_arrow(focus_plane_stats['Track']))
            trkstr.append(f"{focus_plane_stats['Track']:.0f}")
            trkstr.append("°")
            track = "".join(trkstr)
            # vertical speed is an interesting one; we are limited to 6 characters:
            # 1 for indicator, 1 for sign, and 4 for values
            if altitude_multiplier == 1:
                vs_i = int(round(focus_plane_stats['VertSpeed'], 0))
                vs_str = f"{vs_i}"
                if abs(vs_i) >= 10000:
                    vs_str = f"{(vs_i / 1000):.1f}"
            else: # m/s; do something similar like how we display Range
                vs_i = round(focus_plane_stats['VertSpeed'], 1)
                if abs(vs_i) >= 100: # covers even the case of supersonic fully vertical ascent
                    vs_str = f"{vs_i:.0f}"
                else:
                    vs_str = f"{vs_i:.1f}"
            if vs_i > 0:
                vs_str = "+" + vs_str
            elif vs_i == 0:
                vs_str = " " + vs_str
            vs = "V" + vs_str
            rssi = f"{focus_plane_stats['RSSI']}"

            # Get us our API results from focus_plane_api_results
            # If there's no matching API result, we just use the below initialized values
            api_orig = filler_text
            api_dest = filler_text
            api_dpart_delta = filler_text
            api_orig_name = None
            api_orig_city = None
            api_dest_name = None
            api_dest_city = None
            is_diverted = ''
            API_status = 0
            # don't use API results if the plane is on the ground or
            # we hit any of the API limiters
            if not focus_plane_stats['OnGround'] or not api_limiter_reached():
                if api_results_waiting:
                    result = extract_API_results(focus_plane_api_results, focus_plane, no_trigger=True)
                else:
                    result = extract_API_results(focus_plane_api_results, focus_plane, no_trigger=False)
                if result:
                    res_div: dict = result.get('Diverted', {})
                    is_diverted = res_div.get('type', '')
                    if PREFER_ICAO_CODES:
                        api_orig = result['OriginICAO']
                    else:
                        api_orig = result['Origin']

                    if not api_orig:
                        api_orig = filler_text
                    if api_orig and is_diverted == 'diverted_from':
                        api_orig = '-' + api_orig

                    if PREFER_ICAO_CODES:
                        api_dest = result['DestinationICAO']
                    else:
                        api_dest = result['Destination']
                    if not api_dest:
                        api_dest = filler_text
                    # make sure we got a string to edit
                    # (super edge case the API doesn't know where a flight is diverting to, for some reason)
                    if api_dest and is_diverted == 'diverted_to':
                        api_dest = '-' + api_dest

                    api_dpart_time = result['Departure']
                    if api_dpart_time is not None:
                        api_dpart_delta = strfdelta(
                            (datetime.datetime.now(datetime.timezone.utc)
                                - api_dpart_time),
                            "{H}h{M:02}m"
                        )
                    else:
                        api_dpart_delta = filler_text
                    api_orig_name = result['OriginInfo'][0]
                    api_orig_city = result['OriginInfo'][1]
                    api_dest_name = result['DestinationInfo'][0]
                    api_dest_city = result['DestinationInfo'][1]
                    API_status = result['Status']

            # API error indicators
            if API_status == 2:
                api_orig = "!API"
                api_dest = "FAIL"
            if API_status == 3:
                api_orig = "!CON"
                api_dest = "FAIL"

            ext_detail_reg_mismatch = False
            # used for determining if we should append the registration to the description string
            if focus_plane_stats['Registration']:
                if focus_plane_stats['Flight'] != focus_plane_stats['Registration'].replace("-", ""):
                    ext_detail_reg_mismatch = True

            # Get all the other info from the focus plane provided by the database (if available)
            # Example outputs (non-exhaustive):
            # "2025 BOEING 787-8 Dreamliner | United Airlines"
            # "1998 CESSNA T182 Turbo Skylane | DOE JOHN"
            # "2024 BELL 429 GlobalRanger (LADD aircraft) | CITY OF CHICAGO DEPARTMENT OF POLICE"
            # "BOEING-VERTOL CH-47 Chinook (Military aircraft) | Air Mobility Command"
            # "BOEING KC-135R/T Stratotanker (Military aircraft)"
            # "NORTHROP GRUMMAN RQ-4 Global Hawk (Military aircraft) REG:11-2046 SQWK:7400" (only with EXTENDED_DETAILS enabled)
            # "Aircraft type: High Vortex Large (75000-300000 lbs) (PIA aircraft) | ForeFlight"
            # "FlightAware (PIA aircraft)"
            aircraft_str_ = []
            if focus_plane_stats['Distressed']:
                match focus_plane_stats['Squawk']:
                    case "7500":
                        squawkdesc = "Aircraft Hijacking"
                    case "7600":
                        squawkdesc = "Radio Failure"
                    case "7700":
                        squawkdesc = "General Emergency"
                    case _:
                        squawkdesc = ""
                aircraft_str_.append(f"This aircraft has declared an emergency: {squawkdesc} | ")
            if focus_plane_stats['AircraftDesc']:
                aircraft_str_.append(focus_plane_stats['AircraftDesc'])
            else:
                if focus_plane_stats['ICAOType'] != "None":
                    aircraft_str_.append(f"Aircraft type: {focus_plane_stats['ICAOType']}")
                    if focus_plane_stats['CategoryDesc'] != "None": # fallback on what ADS-B reports
                        aircraft_str_.append(f", {focus_plane_stats['CategoryDesc']}")
                else:
                    if focus_plane_stats['CategoryDesc'] != "None":
                        aircraft_str_.append(f"Aircraft type: {focus_plane_stats['CategoryDesc']}")
            if (part1 := "".join(aircraft_str_)): # if any of the above proved true
                if focus_plane_stats['TrackingFlag'] != "None":
                    aircraft_str_.append(f" ({focus_plane_stats['TrackingFlag']} aircraft)")
                if EXTENDED_DETAILS:
                    if ext_detail_reg_mismatch:
                        # Only append the registration if the callsign isn't already using it
                        aircraft_str_.append(f" REG:{focus_plane_stats['Registration']}")
                    if focus_plane_stats['Squawk']:
                        aircraft_str_.append(f" SQWK:{focus_plane_stats['Squawk']}")
            if focus_plane_stats['Operator']: # airline
                if part1: aircraft_str_.append(" | ")
                if focus_plane_stats['OperatorAKA']:
                    aircraft_str_.append(f"{focus_plane_stats['OperatorAKA']}")
                    if EXTENDED_DETAILS and focus_plane_stats['Telephony']:
                        aircraft_str_.append(f' \"{focus_plane_stats['Telephony']}\"')
                else:
                    if len(focus_plane_stats['Operator']) <= 60:
                        aircraft_str_.append(f"{focus_plane_stats['Operator']}")
                    else: # cut-off really long names
                        aircraft_str_.append(f"{focus_plane_stats['Operator'][:60]}")
                        aircraft_str_.append("...")
                if focus_plane_stats['TrackingFlag'] != "None" and not part1:
                    aircraft_str_.append(f" ({focus_plane_stats['TrackingFlag']} aircraft)")
            else: # use the owner
                if focus_plane_stats['Owner']:
                    if part1: aircraft_str_.append(" | ")
                    if len(focus_plane_stats['Owner']) <= 60:
                        aircraft_str_.append(f"{focus_plane_stats['Owner']}")
                    else:
                        aircraft_str_.append(f"{focus_plane_stats['Owner'][:60]}")
                        aircraft_str_.append("...")
                    if focus_plane_stats['TrackingFlag'] != "None" and not part1:
                        aircraft_str_.append(f" ({focus_plane_stats['TrackingFlag']} aircraft)")
                else: # no aircraft details nor owner/operator available
                    pass # don't do anything
            if not aircraft_str_ and focus_plane_stats['ID'].startswith("~"):
                aircraft_str_ = ["NO ADD'L INFO (TIS-B Contact)"]

            # Generate more detailed journey detail/provide API error messages
            # Examples:
            # "San Francisco to Singapore (San Francisco Intl to Singapore Changi)"
            # "Departed from Hollywood Burbank Airport (Burbank)"
            # "First seen near Broadus"
            journey_str = ""
            if not api_limiter_reached():
                # no need to use a match statement here, elif good enough
                if API_status == 0 or API_status == 4:
                    if api_orig_name and api_dest_name:
                        jstr = []
                        if is_diverted == 'diverted_from':
                            jstr.append("Diverted from ")
                        jstr.append(f"{api_orig_city}")
                        if is_diverted == 'diverted_to':
                            jstr.append(" diverted to ")
                        else:
                            jstr.append(" to ")
                        jstr.append(f"{api_dest_city} ")
                        jstr.append(f"({api_orig_name} to {api_dest_name})")
                        journey_str = ''.join(jstr)
                    elif api_orig_name and not api_dest_name: # position-only flight
                        journey_str = f"Departed from {api_orig_name} ({api_orig_city})"
                    elif api_orig_city and not api_orig_name: # instance where an origin airport is unknown
                        journey_str = f"First seen near {api_orig_city}"
                elif API_status == 1:
                    journey_str = "No API result for this flight."
                elif API_status == 2:
                    journey_str = "API call for this flight failed."
                elif API_status == 3:
                    journey_str = "Connection error, check network."
            if not ENHANCED_READOUT_AS_FALLBACK: # only show the below if ENHANCED_READOUT isn't used
                if api_limiter_reached():
                    if API_cost_limit_reached:
                        journey_str = "API cost limit reached."
                    elif API_schedule_triggered:
                        journey_str = "No API calls this hour."
                    elif API_daily_limit_reached:
                        journey_str = "API daily call limit reached."
                elif not API_KEY:
                    journey_str = "API disabled, route info unavailable."

            # Finally, concatenate it all
            aircraft_str = ""
            if (aircraft_deets := "".join(aircraft_str_)) and journey_str:
                aircraft_str = aircraft_deets + " --- " + journey_str
            elif not aircraft_deets and journey_str:
                aircraft_str = journey_str
            elif aircraft_deets and not journey_str:
                aircraft_str = aircraft_deets
            else:
                aircraft_str = "NO ADD'L INFO"

            active_stats = {
                'Callsign': flight_name,
                'Origin': api_orig,
                'Destination': api_dest,
                'FlightTime': api_dpart_delta,
                'Altitude': alt,
                'Speed': gs,
                'Distance': distance,
                'Country': iso,
                'Latitude': lat,
                'Longitude': lon,
                'Track': track,
                'VertSpeed': vs,
                'RSSI': rssi,
                'AircraftInfo': normalize(strip_accents(aircraft_str)),
                'is_UAT': True if focus_plane_stats['Source'] == 'UAT' else False,
            }
        # end of active stats section

        if not NOFILTER_MODE:
            if active_stats: active_plane_display = True
            else: active_plane_display = False
        else:
            active_plane_display = False

        idle_data = idle_stats
        active_data = active_stats
        idle_data_2 = idle_stats_2
        if DISPLAY_IS_VALID:
            process_time2[1] = round((time.perf_counter() - displayfeeder_start) * 1000, 3)
        else:
            process_time2[1] = 0.

        # special handling for when we are tracking a specific aircraft under FOLLOW_THIS_AIRCRAFT
        if focus_plane_stats and focus_plane_stats['ID'] == FOLLOW_THIS_AIRCRAFT:
            if (
                focus_plane_stats['Altitude'] < HEIGHT_LIMIT
                and focus_plane_stats['Distance'] < RANGE
                and not api_limiter_reached()
            ): # if the specific aircraft is within our range and height limits
                ENHANCED_READOUT = ENHANCED_READOUT_INIT # should be False if we are using the API successfully
            else: # if the plane we're following is outside of the RANGE
                ENHANCED_READOUT = True
        else: # for all other aircraft
            if API_KEY and not api_limiter_reached() and not ENHANCED_READOUT_INIT: # conditions when ENHANCED_READOUT should be False
                ENHANCED_READOUT = False
            elif API_KEY and api_limiter_reached() and ENHANCED_READOUT_AS_FALLBACK: # control when we should switch to ENHANCED_READOUT
                ENHANCED_READOUT = True
            else:
                ENHANCED_READOUT = ENHANCED_READOUT_INIT

        if 'enhanced_readout_wait_condition' in globals():
            with enhanced_readout_wait_condition: # tell the API Fetcher this thread is done
                enhanced_readout_wait_condition.notify()

    def run_loop(self):
        def keep_alive():
            self.loop.call_later(1, keep_alive)
        keep_alive()
        self.loop.run_forever()

    def end_thread(self, message):
        self.loop.stop()

class dump1090Watchdog:
    """ Monitors if dump1090 data is available while the main loop of FlightGazer is running.
    If the amount of `dump1090_failures` exceeds `dump1090_failures_to_watchdog_trigger`
    this 'watchdog' will get kicked and will suspend reading dump1090 for a set amount of time.
    """
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        register_signal_handler(self.loop, self.watchdog, signal=KICK_DUMP1090_WATCHDOG, sender=main_loop_generator)
        register_signal_handler(self.loop, self.end_thread, signal=END_THREADS, sender=sigterm_handler)
        self.run_loop()

    def watchdog(self, message):
        global DUMP1090_IS_AVAILABLE, relevant_planes, watchdog_triggers
        global lockstep_corrector, dump1090_json_age
        global CLOCK_CENTER_ENABLED, CLOCK_CENTER_ROW, CLOCK_CENTER_ROW_2ROWS
        DUMP1090_IS_AVAILABLE = False

        # indirectly let the other threads know that dump1090 is not available
        relevant_planes.clear()
        lockstep_corrector = 0
        dump1090_json_age = [0., 0.]
        watchdog_triggers += 1
        write_bad_state_semaphore(True)

        if watchdog_triggers > (watchdog_setpoint - 1):
            main_logger.error(f"{dump1090} watchdog has been triggered too many times ({watchdog_setpoint}).")
            main_logger.error(f">>> Permanently disabling {dump1090} readout for this session.")
            main_logger.error(f"If this is a remote {dump1090} connection, please check your internet connectivity.")
            main_logger.error(f"If {dump1090} is running on this machine, please check the {dump1090} service.")
            main_logger.error("Please correct the underlying issue and restart FlightGazer.")
            systemd_notify(f'STATUS=DEGRADED: No longer parsing {dump1090} data.')
            # override the center row on the display with a message about no ads-b data
            if DISPLAY_IS_VALID and not CLOCK_CENTER_ROW_CYCLE:
                CLOCK_CENTER_ENABLED = True
                CLOCK_CENTER_ROW_2ROWS = False
                CLOCK_CENTER_ROW['ROW1'] = 2
                CLOCK_CENTER_ROW['ROW2'] = None
            return
        main_logger.error(f">>> Suspending checking {dump1090} for 15 minutes. This is occurrence: {watchdog_triggers}.")
        systemd_notify(f'STATUS=DEGRADED: {dump1090} parsing temporarily suspended due to internal watchdog.')
        time.sleep(900)
        main_logger.info(f"Re-enabling {dump1090} readout.")
        write_bad_state_semaphore(False)
        DUMP1090_IS_AVAILABLE = True
        systemd_notify('STATUS=Normal operation.')

    def run_loop(self):
        def keep_alive():
            self.loop.call_later(1, keep_alive)
        keep_alive()
        self.loop.run_forever()

    def end_thread(self, message):
        self.loop.stop()

def brightness_controller() -> None:
    """ Changes desired display brightness based on current environment
    (ex: values of `ENABLE_TWO_BRIGHTNESS` or `sunset_sunrise`)
    Needs to run in its own thread. """
    global current_brightness, is_night
    if not ENABLE_TWO_BRIGHTNESS:
        main_logger.info("Dynamic brightness is disabled.")
        main_logger.info(f"Display will remain at a static brightness ({BRIGHTNESS}).")
        return

    if ACTIVE_PLANE_DISPLAY_BRIGHTNESS is not None:
        main_logger.info(f"Display will change to brightness level {ACTIVE_PLANE_DISPLAY_BRIGHTNESS} when an aircraft is detected.")

    try:
        switch_time1 = datetime.datetime.strptime(BRIGHTNESS_SWITCH_TIME['Sunrise'], "%H:%M").time()
        switch_time2 = datetime.datetime.strptime(BRIGHTNESS_SWITCH_TIME['Sunset'], "%H:%M").time()
        if switch_time1 > switch_time2:
            current_brightness = BRIGHTNESS
            main_logger.warning(f"Desired sunrise time \'{BRIGHTNESS_SWITCH_TIME['Sunrise']}\' "
                                f"is after sunset \'{BRIGHTNESS_SWITCH_TIME['Sunset']}\'")
            main_logger.info(">>> Display brightness will not dynamically change "
                             f"based on time-of-day and will remain a static brightness. ({BRIGHTNESS})")
            return
        main_logger.info("Dynamic brightness is enabled.")
        main_logger.info(f"Display will change to brightness level {BRIGHTNESS} at sunrise and {BRIGHTNESS_2} at sunset.")
        if ACTIVE_PLANE_DISPLAY_BRIGHTNESS is not None and DISABLE_ACTIVE_BRIGHTNESS_AT_NIGHT:
            main_logger.info("DISABLE_ACTIVE_BRIGHTNESS_AT_NIGHT is enabled, the display will use brightness"
                             f" level {BRIGHTNESS_2} when an aircraft is detected at night.")

    except Exception: # if BRIGHTNESS_SWITCH_TIME cannot be parsed, do not dynamically change brightness
        current_brightness = BRIGHTNESS
        main_logger.warning("Cound not parse BRIGHTNESS_SWITCH_TIME. This is required as a fallback.")
        main_logger.info(">>> Display brightness will not dynamically change "
                         f"based on time-of-day and will remain a static brightness. ({BRIGHTNESS})")
        return

    while True: # if the above tests pass, this thread can go to work
        current_time = datetime.datetime.now().astimezone()
        brightness_now = current_brightness
        if ((sunset_sunrise['Sunrise'] is None or sunset_sunrise['Sunset'] is None)
            or not USE_SUNRISE_SUNSET):
            # note that depending on location and time of year, sunrise and sunset times can be None
            # thus we fall back on BRIGHNESS_SWITCH_TIME values (at this point the values have been known to work)
            sunrise_time = datetime.datetime.combine(current_time.date(), switch_time1).astimezone()
            sunset_time = datetime.datetime.combine(current_time.date(), switch_time2).astimezone()
        else:
            sunrise_time = sunset_sunrise['Sunrise']
            sunset_time = sunset_sunrise['Sunset']

        if ACTIVE_PLANE_DISPLAY_BRIGHTNESS is not None and active_plane_display:
            # current_brightness = ACTIVE_PLANE_DISPLAY_BRIGHTNESS
            pass # let the display driver handle the brightness in this scenario
        else:
            if current_time > sunrise_time and current_time < sunset_time:
                current_brightness = BRIGHTNESS
                is_night = False
            else:
                current_brightness = BRIGHTNESS_2
                is_night = True
        if current_brightness != brightness_now:
            main_logger.debug(f"Brightness changed from {brightness_now} to {current_brightness}")

        time.sleep(5)

def display_FPS_counter(display_instance) -> None:
    """ Poll the performance of the display animator (and other attributes). (Needs to run in its own thread) """
    def write_out() -> None:
        global process_time, display_fps, display_failures
        process_time[3] = render_time[0]
        display_fps = render_time[1]
        display_failures = broken_display_count

    while True:
        render_time = [0.0, 0.0]
        broken_display_count = display_failures

        if DISPLAY_IS_VALID: # recall: this can change if the display driver breaks
            try:
                render_time = display_instance.render_time
                broken_display_count = display_instance.itbroke_count
            except AttributeError:
                main_logger.debug("Display attribute polling thread has crashed.", exc_info=True)
                write_out()
                return
        else:
            main_logger.info("Display is no longer valid. (Did it crash?). Stopping polling thread.")
            write_out()
            return

        write_out()
        time.sleep(1)

class WriteState:
    """ Write to a json in `/run/FlightGazer` every `LOOP_INTERVAL` that dumps almost
    all the values stored in the globals. Essentially what `print_to_console()` does but now
    accessible outside of FlightGazer. Could be useful for other programs. Runs when all data processing threads
    are done working as to not interrupt their processing. """

    def __init__(self):
        global state_json
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        register_signal_handler(self.loop, self.export_FlightGazer_state, signal=LOOP_WORK_COMPLETE, sender=PrintToConsole.print_to_console)
        register_signal_handler(self.loop, self.end_thread, signal=END_THREADS, sender=sigterm_handler)
        self.run_dir = Path("/run/FlightGazer")
        self.can_run_flag: bool = True
        # self.run_dir = CURRENT_DIR # debug on Windows and comment out the OS check block below
        self.json_file = Path(self.run_dir, "current_state.json")
        self.json_file_tmp = Path(self.run_dir, "current_state.tmp")
        if (
            not WRITE_STATE
            or not is_posix
            or not Path('/run').exists()
        ):
            main_logger.info("FlightGazer state will not be written. (Not running on Linux or /run does not exist.)")
            self.can_run_flag = False
            return
        if not self.run_dir.exists():
            try:
                self.run_dir.mkdir(parents=True, exist_ok=True)
                main_logger.debug(f"Creating directory {self.run_dir} for FlightGazer state.")
            except Exception:
                main_logger.warning(f"Could not create directory {self.run_dir} for FlightGazer state.")
                self.can_run_flag = False
                return
        if not self.json_file.exists():
            try:
                self.json_file.touch(exist_ok=True)
            except Exception:
                main_logger.warning(f"Could not create file {self.json_file} for FlightGazer state.")
                self.can_run_flag = False
                return

        state_json = self.json_file
        main_logger.debug(f"State file will be written to \'{self.run_dir}\' and writing thread is now running.")
        self.run_loop()

    def export_FlightGazer_state(self, message) -> None:
        global process_time2
        if not self.can_run_flag: return
        try:
            export_start = time.perf_counter()
            time_now = datetime.datetime.now()
            FlightGazer = {
                'start_date': STARTED_DATE.strftime("%Y-%m-%dT%H:%M:%S"),
                'start_time': START_TIME,
                'runtime': timedelta_clean(time.monotonic() - START_TIME),
                'version': VERSION,
                'config_version': config_version,
                'refresh_rate_sec': LOOP_INTERVAL,
                'distance_unit': distance_unit,
                'speed_unit': speed_unit,
                'altitude_unit': altitude_unit,
                'clock_24hr': CLOCK_24HR,
                'sunrise_and_sunset': [
                    idle_data_2['SunriseSunset'].split(" ")[0][1:],
                    idle_data_2['SunriseSunset'].split(" ")[1][1:]
                    ] if idle_data_2['SunriseSunset'] else None,
                'filter_settings': {
                    'range_limit': float(RANGE),
                    'height_limit': float(HEIGHT_LIMIT),
                    'follow_this_aircraft': FOLLOW_THIS_AIRCRAFT if FOLLOW_THIS_AIRCRAFT else None,
                    'location_timeout_sec': LOCATION_TIMEOUT,
                    'flyby_staleness_min': FLYBY_STALENESS,
                },
            }
            receivers = {
                'dump1090_is_available': DUMP1090_IS_AVAILABLE,
                'dump1090_json': DUMP1090_JSON,
                'dump978_json': DUMP978_JSON,
                'using_filesystem': USING_FILESYSTEM,
                'using_filesystem_978': USING_FILESYSTEM_978,
                'dump1090_type': dump1090 if DUMP1090_JSON is not None else None,
                'location_is_set': LOCATION_IS_SET,
                'response_time_ms': process_time[0],
                'dump1090_json_data_age_sec': (
                    round(dump1090_json_age[0]
                          - determined_time_offset, 3)
                    if not USING_FILESYSTEM
                    else round(dump1090_json_age[0], 3)
                ),
                'dump978_json_data_age_sec': (
                    None if not DUMP978_JSON
                    else (
                        round(dump1090_json_age[1]
                              - determined_time_offset, 3)
                        if not USING_FILESYSTEM_978
                        else round(dump1090_json_age[1], 3)
                    )
                ),
                'polling_drift_correction_ms': round(lockstep_corrector * 1000, 3),
                'json_size_KiB': round(runtime_sizes[0] / 1024, 3),
                'json_transfer_rate_MiB_per_sec': (
                    0. if process_time[0] == 0
                    else round((runtime_sizes[0] * 1000)
                               /(process_time[0] * 1048576), 3)
                ),
                'json_processing_time_ms': process_time2[2],
                'json_processing_rate_MiB_per_sec': (
                    0. if process_time2[2] == 0
                    else round((runtime_sizes[0] * 1000)
                               /(process_time2[2] * 1048576), 3)
                ),
                'filtering_and_algorithm_time_ms': process_time[1],
                'is_airspy': is_airspy,
                'receiver_stats': receiver_stats,
            }

            plane_stats = {
                'currently_tracking': general_stats['Tracking'] if general_stats else 0,
                'current_range': general_stats['Range'] if general_stats else 0,
                'current_range_rms': general_stats['Average'] if general_stats else 0,
                'flybys_today': len(unique_planes_seen),
                'last_unique_plane': unique_planes_seen[-1] if unique_planes_seen else None,
                'aircraft_selections': selection_events,
                'high_priority_events': high_priority_events,
                'average_relevant_planes_in_area': round(plane_load[0], 3),
                'average_algorithm_active_time_sec': round(plane_load[1], 1),
                'algorithm_use_today': strfdelta(algorithm_daily_runtime,
                                                 fmt='{H:02}:{M:02}:{S:02}',
                                                 inputtype='s'),
                'distant_detected_today': True if super_far_plane else False,
                'distant_time_today': strfdelta(determination_symphony,
                                                 fmt='{H:02}:{M:02}:{S:02}',
                                                 inputtype='s'),
                'peak_distance_today': general_stats['Max'] if general_stats else 0,
                'total_distant_aircraft': len(unique_distant_planes),
                'no_filter': NOFILTER_MODE,
                'focus_plane_iter': focus_plane_iter,
                'focus_plane_screen_time_sec': focus_plane_infocus * LOOP_INTERVAL,
                'focus_plane_TTL_sec': focus_plane_TTL * LOOP_INTERVAL,
                'focus_plane_ids_discard': list(focus_plane_ids_discard),
                'focus_plane_ids_scratch': list(focus_plane_ids_scratch),
                'focus_plane': focus_plane if focus_plane else None,
                'high_priority_plane': selection_override,
                'in_range': len(relevant_planes),
                'relevant_planes': relevant_planes if not NOFILTER_MODE else None,
            }

            api_db_stats: dict | None = None
            if API_cache_present:
                api_db_stats = {
                    'total_queries': api_db_performance[0],
                    'hits': api_db_performance[6],
                    'empty_results': api_db_performance[1],
                    'errors': api_db_performance[2],
                    'commits': api_db_performance[5],
                    'average_response_times_ms': round(api_db_performance[3], 3),
                    'last_response_time_ms': round(api_db_performance[4], 3)
                }
            api_stats = {
                'api_enabled': True if API_KEY else False,
                'api_key': f"*****{API_KEY[-5:]}" if API_KEY else None,
                'successful_calls': api_hits[0],
                'failed_calls': api_hits[1],
                'calls_with_no_data': api_hits[2],
                'cache_hits': api_hits[3],
                'baseline_use': api_usage_cost_baseline,
                'cost_today': estimated_api_cost,
                'estimated_use': api_usage_cost_baseline + estimated_api_cost,
                'api_cost_limit_reached': API_cost_limit_reached,
                'api_daily_limit_reached': API_daily_limit_reached,
                'api_schedule_triggered': API_schedule_triggered,
                'last_api_response_time_ms': process_time[2],
                'last_api_result': focus_plane_api_results[-1],
                'api_cache_stats': api_db_stats
            }

            database_info = {
                'database_connected': DATABASE_CONNECTED,
                'database_version': database_ver,
                'total_queries': database_stats[0],
                'empty_results': database_stats[1],
                'errors': database_stats[2],
                'average_response_times_ms': round(database_stats[3], 3),
                'last_response_time_ms': round(database_stats[4], 3)
            }

            # intermediate variables because the following as ternary setups get wild
            driver_str: str | None = None
            if DISPLAY_IS_VALID:
                if not EMULATE_DISPLAY:
                    driver_str = 'rgbmatrix'
                else:
                    driver_str = 'RGBMatrixEmulator'
            current_brightness_val: int | None = None
            if DISPLAY_IS_VALID:
                if (
                    active_plane_display
                    and ACTIVE_PLANE_DISPLAY_BRIGHTNESS is not None
                ):
                    if DISABLE_ACTIVE_BRIGHTNESS_AT_NIGHT and is_night:
                        current_brightness_val = current_brightness
                    else:
                        current_brightness_val = ACTIVE_PLANE_DISPLAY_BRIGHTNESS
                else:
                    current_brightness_val = current_brightness
            display_status = {
                'no_display_mode': NODISPLAY_MODE,
                'display_is_valid': DISPLAY_IS_VALID,
                'driver': driver_str,
                'journey_plus_enabled': JOURNEY_PLUS,
                'enhanced_readout_enabled': ENHANCED_READOUT,
                'enhanced_readout_fallback_running': True if (
                    ENHANCED_READOUT != ENHANCED_READOUT_INIT
                    ) else False,
                'show_even_more_info': SHOW_EVEN_MORE_INFO,
                'display_formatting_time_ms': process_time2[1],
                'fps': display_fps,
                'render_time_ms': process_time[3],
                'current_brightness': current_brightness_val,
                'current_mode': (
                    None if not DISPLAY_IS_VALID
                    else (
                        'active (plane display)'
                        if active_plane_display
                        else 'idle (clock)'
                    )
                ),
                'data_for_screen': (
                    None if not DISPLAY_IS_VALID
                    else (
                        active_data
                        if active_plane_display
                        else idle_data
                    )
                ),
            }

            runtime_status = {
                'interactive_mode': INTERACTIVE,
                'last_console_print_time_ms': process_time2[0],
                'last_json_export_time_ms': process_time2[3],
                'total_data_processed_GiB': round(runtime_sizes[1] / 1073741824, 6),
                'total_API_data_received_MiB': round(runtime_sizes[2] / 1048576, 3),
                'estimated_time_offset_sec': round(determined_time_offset, 6),
                'verbose_mode': VERBOSE_MODE,
                'inside_tmux': INSIDE_TMUX,
                'flyby_stats_present': flyby_stats_present,
                'watchdog_triggered': True if (
                    not DUMP1090_IS_AVAILABLE
                    and watchdog_triggers > 0
                    ) else False,
                'dump1090_failures': dump1090_failures,
                'watchdog_triggers': watchdog_triggers,
                'really_active_adsb_site': really_active_adsb_site,
                'really_really_active_adsb_site': really_really_active_adsb_site,
                'range_too_large': range_too_large,
                'combined_feed': combined_feed,
                'display_failures': None if NODISPLAY_MODE else display_failures,
                'other_errors': unexpected_oops,
                'cpu_percent': resource_usage[0],
                'cpu_temp_C': resource_usage[2],
                'memory_MiB': resource_usage[1],
                'pid': this_process.pid,
            }

            if WX_API_data:
                output = {
                'FlightGazer': FlightGazer,
                'receivers': receivers,
                'plane_stats': plane_stats,
                'api_stats': api_stats,
                'weather_data': WX_API_data,
                'database_stats': database_info,
                'display_status': display_status,
                'runtime_status': runtime_status,
                'time_now': time_now.strftime("%Y-%m-%dT%H:%M:%S"),
                }
            else:
                output = {
                    'FlightGazer': FlightGazer,
                    'receivers': receivers,
                    'plane_stats': plane_stats,
                    'api_stats': api_stats,
                    'database_stats': database_info,
                    'display_status': display_status,
                    'runtime_status': runtime_status,
                    'time_now': time_now.strftime("%Y-%m-%dT%H:%M:%S"),
                }

            with open(self.json_file_tmp, 'w') as f:
                if ORJSON_IMPORTED:
                    f.write(orjson.dumps(output, option=orjson.OPT_INDENT_2).decode())
                else:
                    f.write(json.dumps(output)) # no indentation, it's like 50x slower than orjson (from the orjson docs)
            # no fsync (we should be in memory anyways)
            os.replace(self.json_file_tmp, self.json_file)
            process_time2[3] = round((time.perf_counter() - export_start) * 1000, 3)

        except Exception as e:
            main_logger.exception(f"Could not write to {self.json_file}. Error: {e}")
            main_logger.error("Writing state to json has stopped.")
            process_time2[3] = 0.
            self.json_file.unlink(missing_ok=True)
            self.can_run_flag = False
            return

    def run_loop(self):
        def keep_alive():
            self.loop.call_later(1, keep_alive)
        keep_alive()
        self.loop.run_forever()

    def end_thread(self, message):
        self.loop.stop()

@lru_cache(maxsize=500) # the maxsize is based on worst-case using NO_FILTER mode (roughly 500 aircraft)
def operator_lookup(callsign: str) -> dict | None:
    """ Lookup the operator of a given callsign from our database. This will try to look at the cache first
    from `callsign_lookup_cache` and then the lookup tables from `operators.py`. If there is a match, this function will
    store the result in the cache for faster lookup, as it's expected this function will be called for each active plane inside
    the given RANGE and at every `LOOP_INTERVAL`. Worst case scenario is when `NO_FILTER` is enabled + very active ADS-B site (~300 planes).
    The LRU cache is used by the main loop and management handled by `AirplaneParser`. In NO_FILTER mode the LRU cache is never cleared.
    Dictionary keys are `3Ltr`, `Company`, `Country`, `Telephony`, and `FriendlyName`. """
    global callsign_lookup_cache

    def lookup(input: str) -> dict | None:
        # pre-filtering to minimize lookups (note this shouldn't be given an ICAO hex)
        # examples:
        # "AAL123" -> Yes
        # "N123AB" -> None
        # "TORCH23" -> None
        # "0UTLAW75" -> None
        # "RPC1825" -> A conflict, this is actually a registration
        # "ABC" -> None | Note: in aussie-land, general aviation just uses the last
        #                 three characters in the registration

        if input is None or not input:
            return None
        try:
            if len(input.strip()) <= 3:
                return None
        except Exception:
            return None
        # if the first 4 characters are letters, this is likely a vanity callsign or military callsign
        if input[:4].isalpha():
            return None
        if not (test_str := input[:3].upper()).isalpha():
            return None

        # check our cache first
        if (result := dict_lookup(callsign_lookup_cache, '3Ltr', test_str)) is not None:
            return result
        else:
            # the way operators.py is structured allows us to implement a trie
            try:
                result = dict_lookup(getattr(op, f'{test_str[0]}_TABLE'), '3Ltr', test_str)
            except AttributeError:
                main_logger.debug(f"Attempt to look up a non-valid input: \'{input}\' evaluated as \'{test_str}\'")
                return None
            if result is not None:
                callsign_lookup_cache.appendleft(result)
            return result

    return lookup(callsign)

@lru_cache(maxsize=500)
def database_lookup(input: str) -> dict:
    """ Functions exactly like `operator_lookup` but with tweaks to handle the database output.
    Given an input ICAO hex, looks at the `database_lookup_cache` first, then uses the database module
    to get a result and appends the result to the cache. Always returns a valid dictionary.
    The LRU cache is used by the main loop and managed by `AirplaneParser` and `aircraft_db_checker()`. """
    global database_lookup_cache, database_stats

    def lookup(icao: str) -> dict:
        default = {
            'icao': icao.upper(),
            'reg': '',
            'type': '',
            'flags': 0, # 0 basically means 'none'
            'desc': '',
            'year': '',
            'ownop': ''
        }
        if icao.startswith('~'):
            return default
        if (result := dict_lookup(database_lookup_cache, 'icao', icao.upper())) is not None:
            return result
        else:
            error_check_init = db.query_errors
            result = db.fetch(icao) # note: no need to use `.upper()` as that's handled by `fetch()` internally
            error_check = db.query_errors
            if result is None: # always return a valid dict of the same structure
                result = default
            if error_check_init == error_check:
                # database query was successful, but found nothing for the provided icao
                # thus, it is safe to append to the cache.
                # If the query errored out, the result from the query is meaningless
                database_lookup_cache.appendleft(result)
            database_stats[0] = db.queries
            database_stats[1] = db.query_misses
            database_stats[2] = error_check
            database_stats[3] = db.average_speed
            database_stats[4] = db.last_access_speed
        return result
    return lookup(input)

def API_Scheduler() -> None:
    """ Thread that compares the current time to `API_SCHEDULE`. Controls the `API_schedule_triggered` global.
    If the `ENABLED` key in `API_SCHEDULE` is set to False, this thread will not run. This function will also run a validation check
    against the values for each key in `API_SCHEDULE` and will log a warning if the values are not valid. """
    if not API_KEY or ENHANCED_READOUT: return
    global API_schedule_triggered
    if not isinstance(API_SCHEDULE, dict) or not API_SCHEDULE or not API_SCHEDULE.get('ENABLED', False):
        main_logger.info("API_SCHEDULE is disabled. API can be used at all times of the day.")
        API_schedule_triggered = False
        return
    main_logger.info("API_SCHEDULE is enabled. Checking its validity...")
    schedule_day_keys = ['SUNDAY', 'MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY', 'FRIDAY', 'SATURDAY']
    valid_char = '-xX'
    subkeys = ['0-11', '12-23']
    no_API_use = '------------'
    error_flag = False
    for key in schedule_day_keys:
        day_subdict = API_SCHEDULE.get(key, None)
        if not day_subdict:
            main_logger.warning(f"API_SCHEDULE.{key} is null. API calls will not be made during this day.")
            API_SCHEDULE[key] = {
                '0-11': no_API_use,
                '12-23': no_API_use,
            }
            error_flag = True
            continue
        if not isinstance(day_subdict, dict):
            main_logger.warning(f"API_SCHEDULE.{key} is not a dictionary. "
                                "API calls will not be made during this day.")
            API_SCHEDULE[key] = {
                '0-11': no_API_use,
                '12-23': no_API_use,
            }
            error_flag = True
            continue
        for subkey in subkeys:
            test_str = day_subdict.get(subkey, None)
            if test_str is None or not isinstance(test_str, str):
                main_logger.warning(f"Time slot {subkey} for {key} could not be found or is not a string. "
                                    "There will be no API calls during that time.")
                API_SCHEDULE[key][subkey] = no_API_use
                error_flag = True
                continue
            if len(test_str) != 12 or not all(c in valid_char for c in test_str):
                main_logger.warning(f"Time slot {subkey} for {key} is not a valid string. "
                                    "There will be no API calls during that time.")
                API_SCHEDULE[key][subkey] = no_API_use
                error_flag = True

    if not error_flag:
        main_logger.info("API_SCHEDULE parsed successfully with no errors.")
    else:
        main_logger.warning("API_SCHEDULE parsed with errors, but will still run. "
                            "The time slot(s) listed above will not be used for API calls.")

    def check_time_slot(day_dict: dict, time_slot_key: str, time_now: datetime.datetime) -> bool:
        """ Given the day dict and time slot key, check if the current time falls within the specified time slot.
        Returns True if the current hour matches with an 'x' in the time slot, otherwise False. """
        time_slot_string = day_dict.get(time_slot_key, no_API_use)
        if time_slot_string[time_now.hour % 12] == 'x' or time_slot_string[time_now.hour % 12] == 'X':
            return True
        return False

    main_logger.debug("Starting API Scheduler thread.")
    while True:
        last_API_schedule_triggered = API_schedule_triggered
        datenow = datetime.datetime.now().astimezone()
        weekday_index = 0 if datenow.isoweekday() == 7 else datenow.isoweekday()
        day_of_week = schedule_day_keys[weekday_index]
        current_day = API_SCHEDULE.get(day_of_week, None)
        if current_day is not None:
            if datenow.hour < 12:
                API_schedule_triggered = not check_time_slot(current_day, '0-11', datenow)
            else:
                API_schedule_triggered = not check_time_slot(current_day, '12-23', datenow)
        else:
            API_schedule_triggered = True # if the day is not found, we assume no API calls are allowed
        if API_schedule_triggered != last_API_schedule_triggered:
            main_logger.debug(f"API_SCHEDULE toggled - API calls disabled: {API_schedule_triggered}")
            if not API_schedule_triggered and focus_plane:
                main_logger.debug(f"Focus plane \'{focus_plane}\' currently being tracked when enabling API; triggering an API call.")
                dispatcher.send(message='', signal=FORCE_REFRESH_API, sender=API_Scheduler)
        time.sleep(10)

class synchronizer():
    """ Used to synchronize and control drift between FlightGazer and dump1090.
    Does a bunch of stuff, see the comments in the code. """

    """ ------ Timing logic and what we're trying to achieve -----
    tl;dr do some phase synchronization and reach/maintain a form of phase-locked loop

    Figure 1: Time slice of key processing points

     Wall Time --->
     ░░░░░░░░▓▓▓▓▓▓▓▓▓▓▓▓▓▓░░░░▒▒▒▒▓▓▓▓//▓▓▓▓
     ^       ^             ^   ^   ^        ^
     |1      |2            |3  |4  |5*      |6

    Key:
        1   = Position data of plane (`seen_pos` in json)
        2   = json timestamp (Unix time on the dump1090 system)
        2-3 = "The Unknowns"
              This is the "uncorrectable" time, which includes
              time mismatch between systems (the majority of this value),
              and other minutae such as jitter in the age data, time for the
              filesystem to write the file and become accessible, our own estimation errors, etc
        3   = FlightGazer starts polling
        3-4 = Data is transferred and received by FlightGazer (`process_time[0]`)
        4   = FlightGazer begins converting the data into an internal form
        4-5 = Data is processed (`process_time2[2]`)
        5   = Processing is complete
        *   = The local Unix time at this point used in the calculations
        2-5 = The json data age (`dump1090_json_age[0]`)
        6   = Time after sleeping for (LOOP_INTERVAL - various time adjustments) and we start polling
              again. (Relationally equivalent to point 3)

    Figure 2: Response curve of json data age

                 Phase 1 <-|-> Phase 2        |-> Phase 3
     ^                     |                  |
     │                     |                  |
     │       ■       ■     |                  |         --- max   ----------------------
     │      ■■      ■■     |                  |                                        |
    A│     ■ ■     ■ ■     |                  |                                        |
    G│    ■  ■    ■  ■    ■■■                 |                                        |
    E│   ■   ■   ■   ■   ■   ■■               |                                        |-- json refresh rate
     │  ■    ■  ■    ■  ■      ■■■            |                                        |
     │ ■     ■ ■     ■ ■          ■■■■■■■■■■■■■■■■■■■   --- target to achieve          |
    s│■      ■■      ■■                                     synchrony                  |
    e│       ■       ■                                  --- min   ----------------------
    c│                                                                                 |-- "The Unknowns" offset
     |                                                                                 |
     │░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░   --- Avg processing time     ----
     │░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░       (duration 3-5 in Figure 1)
     └────────────────────────────────────────────────> --- Baseline
                         Wall Time

    Notes:
    - Jumping from min to max (and vice versa) is referred to as "wrapping around" internally
    - The algorithm to derive the target age is described in the `adjust_target()` function
    - The target age can change over time due to drift when connected to another system;
      the algorithm to determine when to change the target age is described in `drift_watcher()`
    - This whole class is very robust when the json and this program are running on the same system.
      It's when there are two systems involved that we run into complications, mainly just determining
      "The Unknowns" offset as drift occurs and clocks change, etc, and recalculating a new target point.
      As long as the target age is achievable, this setup works very well to keep things locked in phase.
        - If the time offset is negative (eg the remote system has an advanced clock and timestamps are in the future)
        then gg (there are some workarounds elsewhere in this program that attempts to handle this situation but realistically
        it's not *that* big of a deal in the grand scheme of things, we basically just ignore it and focus on keeping drift in check)
    """

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        register_signal_handler(self.loop, self.sync, signal=DATA_UPDATED, sender=main_loop_generator)
        register_signal_handler(self.loop, self.end_thread, signal=END_THREADS, sender=sigterm_handler)
        self.initial_sampling_min = 5
        self.initial_samples = int((self.initial_sampling_min * 60) // LOOP_INTERVAL)
        self.initial_sample_count = 0
        self.deque_size = self.initial_samples + 100
        self.json_age_data = deque([], maxlen=self.deque_size)
        self.json_age_data_window = deque([], maxlen=10)
        self.processing_times = deque([], maxlen=self.deque_size)
        self._drift_corrections = deque(maxlen=self.deque_size) # track if we get stuck trying to correct to an unachievable point
        self.avg_correction = 0.
        self.phase_stage = 0
        self.time_difference = 0. # for debug analysis

        # --- below variables are in seconds
        self.est_json_refresh = 0. # our guess of how often the json gets updated based on the range between min and max json time
        self.max_json_age = 0. # only updates when `adjust_target()` is called
        self.min_json_age = 0. # same as above
        self.avg_json_age = 0. # used when determining if the setup is stable and checking if there are any spikes to the max json time; used for debug analysis
        self.json_age_window_avg = 0. # for debug analysis
        self.avg_processing = 0. # track the processing speed as system load or number of planes changes throughout the day
        self.min_processing = 0. # best processing time to give a maximum bound for the "uncorrectable" time (below)
        # The "uncorrectable" difference is the measure of uncertainty of the self-reported time
        # between FlightGazer and dump1090. If operating across a network, this is essentially the difference
        # between the two system clocks. It's "uncorrectable" because it's outside of FlightGazer's control.
        # This value can change over time as well when connected to a remote system.
        self.est_uncorrectable = 0.
        self.max_uncorrectable = 0.
        # --- tuning parameters
        self.age_target = 0. # the setpoint, controlled by 'adjust_target()`
        self.max_step = 0.01 # limit how far the PID can drift the main loop (in seconds; can change between Phases)

        # give some wiggle room for loop-to-loop variations and for the PID controller to adjust
        # so that we don't end up doing the wrap-around effect. This is a ratio of the derived json refresh speed
        self.sync_buffer = 0.2
        self.buffer_sec = 0. # the sync buffer but based on derived json refresh speed

        # --- hand-tuned coefficients! (oof)
        self.proportional_gain = 0.029
        self.integral_gain = 0.0008
        self.derivative_gain = 0.031
        self.control_error = 0
        self.control_integral = 0
        self.debug_file = Path(CURRENT_DIR, f'drift_calc_{datetime.datetime.now().strftime("%Y-%m-%dT%H%M%S")}.csv')
        self.run_loop()

    def sync(self, message) -> None:
        """ Does what it says on the can. """
        global lockstep_corrector, determined_time_offset
        # handle case when watchdog is triggered
        if not DUMP1090_IS_AVAILABLE:
            lockstep_corrector = 0.
            return

        def pid_controller(setpoint, pv, kp, ki, kd, previous_error, integral, dt):
            """ Thanks Digikey """
            error = setpoint - pv
            integral += error * dt
            derivative = (error - previous_error) / dt
            control = kp * error + ki * integral + kd * derivative
            return control, error, integral

        def corrector() -> None:
            """ Calculate the corrector for the main loop. """
            global lockstep_corrector
            if len(self.json_age_data) > 0:
                self.avg_json_age = sum(self.json_age_data) / len(self.json_age_data)
                self.json_age_data_window.append(self.avg_json_age)
                self.json_age_window_avg = sum(self.json_age_data_window) / len(self.json_age_data_window)

            control, self.control_error, self.control_integral = pid_controller(
                self.age_target,
                dump1090_json_age[0],
                self.proportional_gain,
                self.integral_gain,
                self.derivative_gain,
                self.control_error,
                self.control_integral,
                1 # the timestep, not actual seconds
            )
            # Control the PID output and reinitialize it until the output is below the max_step.
            # This is to keep divergence in check (avoids integral windup)
            if abs(control) > self.max_step:
                lockstep_corrector = self.max_step if control >= 0 else -1 * (self.max_step)
                self.control_error = 0
                self.control_integral = 0
            else:
                lockstep_corrector = control
            self._drift_corrections.append(lockstep_corrector)

        def adjust_target() -> None:
            """ Change the setpoint """
            midpoint = self.est_json_refresh / 2
            # note: if the processing takes longer than half the buffer time, this becomes negative
            # and the target time moves closer to the midpoint rather than closer to the lower bound
            headroom = (self.buffer_sec / 2) - self.avg_processing
            if (desired_target := self.min_json_age + self.buffer_sec - headroom) < self.min_json_age + midpoint:
                # aim closer to the minimum
                self.age_target = desired_target
            else:
                # meet in the middle
                self.age_target = self.min_json_age + midpoint

        def drift_watcher() -> None:
            """ Watches for changes in the upper and lower limits for the json age
            and changes the setpoint when necessary. Will clear the age data history to
            reset the averages calculation if the setpoint is changed. """
            global determined_time_offset
            self.time_difference = dump1090_json_age[0] - self.age_target
            max_json_age_this_loop = max(self.json_age_data)
            min_json_age_this_loop = min(self.json_age_data)
            max_last = self.max_json_age
            min_last = self.min_json_age
            self.min_processing = min(self.processing_times)
            self.avg_processing = sum(self.processing_times) / len(self.processing_times)
            triggered = False
            if (
                min_json_age_this_loop < self.min_json_age
                and abs(self.min_json_age - min_json_age_this_loop) > self.buffer_sec
            ):
                # the lower bound is now noticably lower than last analyzed, adjust the target to compensate
                triggered = True
                reason_text = "due to lower minimum detected"
                self.min_json_age = min_json_age_this_loop
                if max_last > (new_max := self.min_json_age + self.est_json_refresh):
                    self.max_json_age = new_max
            elif max_json_age_this_loop - self.avg_json_age > self.est_json_refresh - self.buffer_sec:
                # a spurious spike in the age which could be due to the uncorrectable time increasing
                # and causing the actual json minimum age to rise as well and we wrap around.
                # Don't reference the max json age over the deque as it will change once the deque is filled with the stable data
                triggered = True
                reason_text = "due to significant spike in json age"
                self.max_json_age = max_json_age_this_loop
                if min_last < (new_min := self.max_json_age - self.est_json_refresh):
                    self.min_json_age = new_min

            # wait to evaluate how the corrections are doing until it's full
            if len(self._drift_corrections) >= self.deque_size:
                self.avg_correction = math.sqrt(
                    sum(x**2 for x in self._drift_corrections)
                    / len(self._drift_corrections)
                )
                if self.avg_correction >= self.max_step - 0.0002:
                    main_logger.debug("Syncronizer stuck in a loop trying to reach an unachieveable setpoint!")
                    main_logger.debug(f"Current age target: {self.age_target:.6f}s, avg corrector: {self.avg_correction:.6f}ms")
                    adjust_target()
                    main_logger.debug(f"Updated setpoint to: {self.age_target:.6f}s")
                    self.json_age_data.clear()
                    self._drift_corrections.clear()
                    self.avg_correction = 0.

            if triggered and len(self.json_age_data) > 20: # lock out the adjustment for these many samples
                main_logger.debug(f"Detected need to change target {reason_text}:")
                main_logger.debug("Min | Max (old bounds / new bounds / detected at this loop): "
                                  f"{min_last:.3f} / {self.min_json_age:.3f} / {min_json_age_this_loop:.3f} | "
                                  f"{max_last:.3f} / {self.max_json_age:.3f} / {max_json_age_this_loop:.3f}")
                self.est_uncorrectable = self.min_json_age - self.avg_processing
                self.max_uncorrectable = self.min_json_age - self.min_processing
                adjust_target()
                self.json_age_data.clear()
                self._drift_corrections.clear()
                self.avg_correction = 0.
                determined_time_offset = self.est_uncorrectable
                main_logger.debug(f"Correcting target to {self.age_target:.3f}s "
                                  f"({abs(self.age_target - self.min_json_age):.3f}s from minimum)"
                                  f", time offset: {determined_time_offset:.6f}s")

        phase_now = self.phase_stage
        if self.phase_stage == 0 and DUMP1090_IS_AVAILABLE: # start the work
            self.phase_stage += 1
            # # ********************* CSV logging for later analysis
            # if VERBOSE_MODE:
            #     with open(self.debug_file, 'w') as stats:
            #         stats.write(f"time,json_age,json_age_avg,correction,age_target,time_difference,process_time_avg\n")
            # # *********************

        self.json_age_data.appendleft(dump1090_json_age[0])
        self.processing_times.appendleft((process_time[0] + process_time2[2]) / 1000)

        # #*********************
        # if VERBOSE_MODE:
        #     with open(self.debug_file, 'a') as stats:
        #         stats.write(f"{time.time():.3f},{dump1090_json_age[0]:.6f},{self.avg_json_age:.6f},"
        #                     f"{lockstep_corrector:.6f},{self.age_target:.6f},{self.time_difference:.6f},{self.avg_processing:.6f}\n")
        # # *********************

        if self.phase_stage == 3:
            drift_watcher()
            corrector()
        elif self.phase_stage == 2:
            # this catches the case when the bounds of the json age change when we're trying to reach
            # the setpoint
            if len(self.json_age_data) >= self.deque_size:
                drift_watcher()
            else:
                self.time_difference = dump1090_json_age[0] - self.age_target
            corrector()

            # check if stable
            if (
                len(self.json_age_data) > int((2 * 60) // LOOP_INTERVAL)
                and self.age_target - (self.buffer_sec / 2)
                < self.avg_json_age < self.age_target + (self.buffer_sec / 2)
            ):
                main_logger.debug("Phase 2 complete. Average json age is within tolerance "
                                  f"({self.buffer_sec / 4:.3f}s) of targeted age.")
                self._drift_corrections.clear()
                self.avg_correction = 0.
                self.phase_stage += 1

        elif self.phase_stage == 1:
            self.initial_sample_count += 1
            if self.initial_sample_count == self.initial_samples:
                self.max_json_age = max(self.json_age_data)
                self.min_json_age  = min(self.json_age_data)
                # derive our fixed constants
                self.est_json_refresh = self.max_json_age - self.min_json_age
                self.buffer_sec = self.est_json_refresh * self.sync_buffer
                # the rest of these can change over time
                self.avg_processing = sum(self.processing_times) / len(self.processing_times)
                self.min_processing = min(self.processing_times)
                self.est_uncorrectable = self.min_json_age - self.avg_processing
                self.max_uncorrectable = self.min_json_age - self.min_processing
                determined_time_offset = self.est_uncorrectable
                adjust_target()
                main_logger.debug("****************************************************************")
                main_logger.debug("Phase 1 complete. Maximum/Minimum json age: "
                                  f"{self.max_json_age:.3f} / {self.min_json_age:.3f} sec.")
                main_logger.debug("Estimated json refresh rate: "
                                  f"{self.est_json_refresh:.3f} (~{round(self.est_json_refresh, 1)}) sec")
                main_logger.debug("Avg/Min retrieval and processing: "
                                  f"{self.avg_processing:.3f} / {self.min_processing:.3f} sec")
                main_logger.debug("Estimated/Max time offset (uncorrectable): "
                                  f"{self.est_uncorrectable:.3f} / {self.max_uncorrectable:.3f} sec")
                main_logger.debug(f"Realistic target: {self.age_target:.3f} sec "
                                  f"({abs(self.age_target - self.min_json_age):.3f} from minimum)")
                main_logger.debug("****************************************************************")
                if abs(determined_time_offset) > 5:
                    main_logger.warning(f"The system clocks between FlightGazer and the remote {dump1090} system need to be synced. "
                                        f"A time difference of {determined_time_offset:.3f} seconds was detected between these two.")
                self.time_difference = dump1090_json_age[0] - self.age_target
                self.phase_stage += 1

        if self.phase_stage != phase_now:
            if self.phase_stage == 1:
                # Phase 1 - Analyze: Probe the minimum and maximum age difference we can get from the dump1090 json; a sweep essentially.
                # Additionally determines the clock offset between FlightGazer and the local system (if running locally this ends
                # up being nearly zero)
                lockstep_corrector = 0.02 # start by inducing a drift of 20 ms
                main_logger.debug(f"Starting Phase 1: Probing time differences. Collecting {self.initial_samples} samples "
                                  f"({self.initial_sampling_min} minutes).")
            elif self.phase_stage == 2:
                # Phase 2 - Correct: Approach target age, then let it settle
                self.max_step = 0.01 # slowly approach the target
                self.json_age_data.clear()
                main_logger.debug("Starting Phase 2: Adjusting drift to achieve target time and check for stability.")
            elif self.phase_stage == 3:
                # Phase 3 - Maintain and Observe: Maintain targeted age and keep track of stats
                self.max_step = 0.005 # settle into a more relaxed correction
                self.json_age_data.clear()
                main_logger.debug("Now maintaining targeted json age and adjusting target time when necessary.")

    def run_loop(self):
        def keep_alive():
            self.loop.call_later(1, keep_alive)
        keep_alive()
        self.loop.run_forever()

    def end_thread(self, message):
        self.loop.stop()

class DistantDeterminator():
    """ Thread that watches when we encounter a plane that has been detected
    way beyond the typical LOS limit (`BEYOND_LOS_LIMIT`) for ADS-B signals.
    Gets triggered by `main_loop_generator.dump1090_loop()`, reads the data packet sent by the function,
    determines if this is the farthest plane in the day, and writes to the global `super_far_plane`.
    Also handles when the `combined_feed` flag is triggered. """
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        register_signal_handler(self.loop, self.comparator, signal=REALLY_FAR_PLANE, sender=main_loop_generator)
        register_signal_handler(self.loop, self.reset_distance, signal=MIDNIGHT_RESET, sender=runtime_accumulators_reset)
        register_signal_handler(self.loop, self.debug_switch, signal=REALLY_FAR_PLANE2, sender=main_loop_generator)
        register_signal_handler(self.loop, self.end_thread, signal=END_THREADS, sender=sigterm_handler)
        self.last_max_distance = 0
        self._far_time_increment = 0
        self._detected = False
        self._really_really_far_plane = False
        self._widespread_notified = False
        self._obviously_combined_increment = 0
        self.run_loop()

    def comparator(self, message: list[dict]):
        global super_far_plane, combined_feed, determination_symphony, unique_distant_planes
        if not message or not isinstance(message, list):
            self._detected = False
            return
        if not self._detected:
            self._detected = True
            main_logger.debug(f"Detected aircraft beyond normal line-of-sight limit ({BEYOND_LOS_LIMIT} nmi) for ADS-B!")
        message.sort(key=lambda x: x['Distance'], reverse=True) # sort by distance
        for packet in message:
            unique_distant_planes.add(packet['ID'])
        for packet in message:
            # heuristics for filtering out glitchy GA aircraft positions
            if packet['RSSI'] > -15:
                continue
            if packet['Altitude'] == 0 or packet['OnGround']:
                continue
            # note this also filters out MLAT; useful for misbehaving MLAT clients
            if packet['NavigationAccuracy'] and packet['NavigationAccuracy'] < 4:
                continue
            if packet['Speed'] and packet['Speed'] / speed_multiplier > 2000:
                continue
            farthest = packet
            break
        else:
            return

        # getting ADS-B signals at this distance is unheard of
        if farthest['Distance'] / distance_multiplier >= 750:
            self._obviously_combined_time += 1

        preempt_log_bypass = False
        self._far_time_increment += 1
        determination_symphony = self._far_time_increment * LOOP_INTERVAL
        if determination_symphony >= 14400 and not self._widespread_notified:
            event_logger.warning("Wow, there's some crazy atmospheric ducting today! (tracking distant aircraft for 4 hours)")
            self._widespread_notified = True

        if (
            # if we've detected really distant aircraft for longer than 12 hours
            (self._far_time_increment * LOOP_INTERVAL >= 43200 # this is really lenient to account for times of widespread ducting
             or self._obviously_combined_increment * LOOP_INTERVAL >= 2698) # 1 to 2 LOOP_INTERVAL(s) before 45 min
            and not combined_feed
        ):
            main_logger.warning(f"{dump1090} might be configured as a combined feed. FlightGazer is only meant for single site feeds.")
            main_logger.info(">>> DXing logging has been disabled.")
            if DISPLAY_IS_VALID:
                main_logger.warning("Maximum range shown on the display will be capped to 300nmi or the equivalent.")
            combined_feed = True

        if farthest['Distance'] > self.last_max_distance:
            # trigger the preemptive logging again if the max distance changes by this much
            if (farthest['Distance'] - self.last_max_distance) / distance_multiplier >= 15:
                preempt_log_bypass = True
            farthest.update({'Datetime': datetime.datetime.now()})
            self.last_max_distance = farthest['Distance']
            super_far_plane = farthest
        # preemptive logging for a really far plane
        if (
            self.last_max_distance / distance_multiplier >= 400
            and (not self._really_really_far_plane or preempt_log_bypass)
            and not combined_feed
            ):
            self._really_really_far_plane = True
            event_logger.warning(f"Detected an exceptional DXing event so far today! This result is preliminary until confirmed at the end of the day.")
            freeze_frame_packet(super_far_plane, show_distance=True)
            event_logger.info("Time spent detecting distant aircraft as of now: "
                    f"{strfdelta(determination_symphony, fmt='{H:02}:{M:02}:{S:02}', inputtype='s')}")
            if determination_symphony >= 2700:
                event_logger.info("There has been significant atmospheric ducting in your area!")

    def reset_distance(self, message):
        global determination_symphony
        if self.last_max_distance != 0:
            main_logger.debug(f"Farthest distance detected was {self.last_max_distance} {distance_unit}. This value has been reset to 0.")
        else:
            main_logger.debug("No distant aircraft detected today.")
        self.last_max_distance = 0
        self._far_time_increment = 0
        determination_symphony = 0
        self._really_really_far_plane = False
        self._widespread_notified = False

    def debug_switch(self, message):
        if self._detected:
            main_logger.debug("No longer detecting extremely distant aircraft.")
        self._detected = False

    def run_loop(self):
        def keep_alive():
            self.loop.call_later(1, keep_alive)
        keep_alive()
        self.loop.run_forever()

    def end_thread(self, message):
        self.loop.stop()

class wx_API():
    """ Get weather info from OpenWeatherMap. """
    # This class could probably live as a separate module...
    # ...but think of the (code) lasagna!
    def __init__(self):
        self.API_URL = 'https://api.openweathermap.org/data/2.5/weather'
        self.successful_calls = 0
        self.failed_calls = 0
        self._API_session = requests.Session()

    def get_weather(self) -> bool:
        """ Get our weather information. Writes to the global `WX_API_data`.
        Returns `True` on success, `False` on any failure.
        Handles conversion from the API's units to the desired `UNITS_WX` values. """
        global WX_API_data, runtime_sizes
        time_now_unix = time.time()
        failed_call_cutoff = 30

        def invalidator():
            """ Invalidates last weather data if we continually fail to
            get API results after 3 hours. """
            global WX_API_data
            if WX_API_data:
                last_timestamp: int = WX_API_data.get('timestamp')
                if last_timestamp and (
                    time_now_unix - last_timestamp > 10800
                ):
                    main_logger.warning("Unable to update weather data after 3 hours.")
                    WX_API_data.clear()

        if not LOCATION_IS_SET:
            WX_API_data.clear()
            return False

        def wx_id_to_string(id: int) -> str:
            """ Match the weather ID to a shortened (<=4 characters) description.
            https://openweathermap.org/weather-conditions """
            category = f'{id}'[0] if id else None
            # stage 1, match specific ID codes
            match id:
                case 200 | 210 | 230:
                    return "-TSM"
                case 201 | 211 | 231:
                    return "TSTM"
                case 202 | 212 | 221 | 232:
                    return "+TSM"
                case 300 | 310:
                    return "-DZL"
                case 302 | 312 | 314:
                    return "+DZL"
                case 500:
                    return "-RN"
                case 502:
                    return "+RN"
                case 503 | 504:
                    return "++RN"
                case 511:
                    return "FZRN"
                case 520:
                    return "-SHR"
                case 521:
                    return "SHWR"
                case 522 | 531:
                    return "+SHR"
                case 600:
                    return "-SNW"
                case 602:
                    return "+SNW"
                case 611 | 613:
                    return "SLT"
                case 612 | 615:
                    return "-SLT"
                case 615 | 616 :
                    return "RSMX"
                case 620 | 621 | 622:
                    return "SSHR"
                case 701:
                    return "MIST"
                case 711:
                    return "SMKE"
                case 721:
                    return "HAZE"
                case 731 | 761:
                    return "DUST"
                case 741:
                    return "FOG"
                case 751:
                    return "SAND"
                case 762:
                    return "ASH"
                case 771:
                    return "SQLL"
                case 781: # lmao, crazy they support reporting tornadoes as a weather condition
                    return "!TRN"
                case 800:
                    return "CLR"
                case 801:
                    return "cFEW"
                case 802:
                    return "cSCT"
                case 803:
                    return "cBKN"
                case 804:
                    return "OVRC"
                case _:
                    pass

            # fallback
            match category:
                case '2':
                    return "TSTM"
                case '3':
                    return "DRZL"
                case '5':
                    return "RAIN"
                case '6':
                    return "SNOW"
                case _: # note: all of category 7 and 8 are covered above
                    return "UKWN"

        def calc_dew_point(temp_c: float, humidity: float | int) -> float | None:
            """ Calculate dew point, given temperature (in Celcius) and relative humidity (as percent).
            Returns dew point in Celcius. Returns `None` if input temp or humidity is unavailable.
            Uses the Bögel modification for accuracy.
            See: https://en.wikipedia.org/wiki/Dew_point#Calculating_the_dew_point """
            if temp_c is None or humidity is None:
                return None
            if humidity <= 0:
                return None
            # no 'a' term as it drops out when simplifying the calculation
            b = 18.678 # unitless
            c = 257.14 # Celcius
            d = 234.5  # Celcius
            exponent = (b - (temp_c / d)) * (temp_c / (c + temp_c))
            gamma = math.log(
                (humidity / 100)
                * math.exp(exponent)
            )
            return round((c * gamma) / (b - gamma), 2)

        def cloudbase(surface_temp_c: float, dew_point_c: float) -> int | None:
            """ Calculates the estimated cloud base.
            Returns value in meters. `surface_temp_c` must be greater than `dew_point_c`.
            Returns `None` if input values are invalid.
            The results of this calculation becomes less meaningful when the sky is <50% cloudy.
            This is not exactly the ceiling, but this gets us close without
            having to resort to polling a nearby METAR. Note that traditionally the
            cloud base is expressed in units above mean sea level, but here this calculation just
            gives us height above ground level.
            Uses the Tom Bradbury method as used by the FAA.
            Additional info: https://github.com/weewx/weewx/blob/master/src/weewx/wxformulas.py """
            if (
                surface_temp_c is None
                or dew_point_c is None
                or surface_temp_c < dew_point_c
            ):
                return None
            try:
                spread = surface_temp_c - dew_point_c
                return int((spread / 8) * 1000)
            except ValueError:
                return None

        def temp_convert(input_temp: float | int, scale: str = 'c') -> float | None:
            """ Convert an input temperature to the desired `scale`.
            Assumes input temperature is in Kelvin for most scales.
            Rounds to two decimal places. Returns `None` for invalid inputs.
            Acceptable `scale` values:
            - `c`: Celcius
            - `f`: Fahrenheit
            - `c-f`: Converts input Celcius to Fahrenheit """
            if input_temp is None: return None
            try:
                match scale:
                    case 'c' | 'C':
                        return round(input_temp - 273.15, 2)
                    case 'f' | 'F':
                        return round((input_temp * 1.8) - 459.67, 2)
                    case 'c-f':
                        return round((input_temp * 1.8) + 32, 2)
                    case _:
                        return input_temp
            except ValueError:
                return None

        def ms_convert(ms: float | int, scale: str = 'mph') -> float | None:
            """ Convert an input velocity in `m/s` to the desired `scale`.
            Rounds to 3 decimal places. Falls back to returning
            `None` for invalid inputs.
            Acceptable `scale` values:
            - `mph`: miles per hour
            - `kt`: knots
            - `kmh`: kilometers per hour """
            if ms is None: return None
            try:
                match scale:
                    case 'mph' | 'MPH' | 'imperial':
                        return round(ms * 2.236936, 3)
                    case 'kt' | 'KT' | 'knot' | 'aeronautical':
                        return round(ms * 1.944012, 3)
                    case 'kmh' | 'KMH' | 'km/h':
                        return round(ms * 3.6, 3)
                    case _:
                        return ms
            except ValueError:
                return None

        def hPa_to_inHg(input: float) -> float | None:
            """ Convert an input pressure in hectopascals to inches of mercury.
            Returns `None` for invalid values. """
            if input is None: return None
            try:
                return round(input / 33.864, 3)
            except ValueError:
                return None

        def elevation_estimator(
            sea_level_pressure_hPa: float | int,
            ground_level_pressure_hPa: float | int,
            reference_temp_k: float | int
        ) -> float | None:
            """ Derives elevation based on pressure at ground level, the corrected
            pressure (sea level, the pressure as reported on weather maps), and the
            current temperature, in K.
            Returns elevation in meters.
            https://en.wikipedia.org/wiki/Barometric_formula """
            if (
                sea_level_pressure_hPa is None
                or ground_level_pressure_hPa is None
                or reference_temp_k is None
            ):
                return None

            R = 8.31432 * 1000 # universal gas constant, N * m / (kmol * K)
            g_0 = 9.80665 # gravitational acceleration, m/s^2
            M_0 = 28.9644 # mean molecular weight of air at sea level, kg/kmol
            P = sea_level_pressure_hPa * 100 # convert to Pascals
            P_b = ground_level_pressure_hPa * 100
            return round(
                (math.log(P / P_b) * (R * reference_temp_k)) / (g_0 * M_0)
                , 3
                )

        def meter_convert(meter: float | int, scale: str = 'ft') -> float | None:
            """ Convert an input distance in meters to the desired `scale`.
            Acceptable `scale` values:
            - `ft`: feet
            - `mi`: miles
            - `nmi`: nautical miles
            - `km`: kilometers
            """
            if meter is None: return None
            try:
                match scale:
                    case 'ft' | 'FT' | 'feet':
                        return round(meter / 0.3048, 3)
                    case 'mi' | 'MI' | 'miles' | 'mile':
                        return round(meter / 1609.344, 3)
                    case 'nmi' | 'NM' | 'nm':
                        return round(meter / 1852, 3)
                    case 'km' | 'KM':
                        return round(meter / 1000, 3)
                    case _:
                        return meter
            except ValueError:
                return None

        auth_header = {'Accept':"application/json; charset=UTF-8"}
        params = {
            'appid': OPENWEATHER_API_KEY,
            'lat': rlat,
            'lon': rlon,
            'units': 'standard',
        }
        start = time.perf_counter()
        try:
            response = self._API_session.get(self.API_URL, headers=auth_header, params=params, timeout=5)
            end = time.perf_counter() - start
            runtime_sizes[2] += len(response.content)
            match response.status_code:
                case 200:
                    pass
                case 401:
                    raise requests.exceptions.HTTPError(
                        f"{response.status_code}: API key did not work."
                    ) from None
                case 404:
                    raise requests.exceptions.HTTPError(
                        f"{response.status_code}: API could not find requested query."
                    ) from None
                case 429:
                    raise requests.exceptions.HTTPError(
                        f"{response.status_code}: Rate limited."
                    ) from None
            response.raise_for_status() # still do this to catch other errors

        except requests.exceptions.HTTPError as e:
            self.failed_calls += 1
            if self.failed_calls < failed_call_cutoff:
                main_logger.warning(f"Weather API call failed. {e}")
            elif self.failed_calls == failed_call_cutoff:
                main_logger.error("Weather API has continually failed. "
                                  "Please correct the underlying issue.")
            invalidator()
            return False
        except requests.exceptions.ConnectionError as e:
            self.failed_calls += 1
            if not VERBOSE_MODE:
                if self.failed_calls < failed_call_cutoff:
                    main_logger.warning("Weather API call failed due to a connection error.")
                elif self.failed_calls == failed_call_cutoff:
                    main_logger.error("Weather API has continually failed. "
                                      "Please correct the underlying issue.")
            else:
                main_logger.warning(f"Weather API call failed due to a connection error. {e}")
            invalidator()
            return False
        except requests.exceptions.Timeout as e:
            self.failed_calls += 1
            if not VERBOSE_MODE:
                if self.failed_calls < failed_call_cutoff:
                    main_logger.warning("Weather API call failed due to a connection timeout.")
                elif self.failed_calls == failed_call_cutoff:
                    main_logger.error("Weather API has continually failed. "
                                      "Please correct the underlying issue.")
            else:
                main_logger.warning(f"Weather API call failed due to a connection timeout. {e}")
            invalidator()
            return False
        except Exception as e:
            self.failed_calls += 1
            if self.failed_calls < failed_call_cutoff:
                main_logger.exception(f"Weather API call failed.")
            elif self.failed_calls == failed_call_cutoff:
                main_logger.error("Weather API has continually failed. "
                                  "Please correct the underlying issue.")
            invalidator()
            return False
        else:
            response_output: dict = response.json()
            self.successful_calls += 1

        timestamp: int = response_output.get('dt') # unix time
        site_name: str = response_output.get('name')
        current_measurements: dict = response_output.get('main')
        try:
            current_weather: dict = response_output.get('weather')[0]
        except AttributeError:
            current_weather = {}
        current_wind: dict = response_output.get('wind')
        current_visibility: int = response_output.get('visibility') # in meters
        try:
            current_clouds: int = response_output.get('clouds').get('all') # percentage
        except AttributeError:
            current_clouds = None
        pressure_corrected: int = current_measurements.get('sea_level')
        pressure_actual: int = current_measurements.get('grnd_level')
        humidity: int = current_measurements.get('humidity')
        conditions_desc = current_weather.get('description')

        conditions = wx_id_to_string(current_weather.get('id'))
        # probably the rarest easter egg you can encounter here
        if conditions == '!TRN':
            event_logger.critical(
                "\"I've a feeling we\'re not in Kansas anymore...\" "
                "(You should probably seek shelter right now)"
            )

        # Recall units:
        # 0 = Aeronautical (°C, kt, ft, mi, hPa)
        # 1 = Metric (°C, m/s, m, km, hPa)
        # 2 = Imperial (°F, mph, ft, mi, inHg)
        # The API returns units in: K, m/s, m, hPa
        # Define the unit strings here for the json
        temp_unit = 'C'
        wind_speed_unit = 'm/s'
        visibility_unit = 'km'
        pressure_unit = 'hPa'
        ceiling_elevation_unit = 'm'

        if (temp_ := current_measurements.get('temp')) is not None:
            temp_c = temp_convert(temp_, 'c')
            match UNITS_WX:
                case 2:
                    temp_now = temp_convert(temp_, 'f')
                case _:
                    temp_now = temp_c

            dew_point = calc_dew_point(temp_c, humidity)
            ceiling = cloudbase(temp_c, dew_point)
            elevation = elevation_estimator(
                pressure_corrected,
                pressure_actual,
                temp_
            )
            # Why calculate elevation? usually the ceiling refers to "above sea level".
            # If needed, a more true-to-tradition result can be used by adding
            # elevation to ceiling. For now, this is calculated because we can.
        else:
            temp_now = temp_
            dew_point = None
            ceiling = None
            elevation = None

        if (wind_spd_now := current_wind.get('speed')):
            gust_now = current_wind.get('gust')
            match UNITS_WX:
                case 0:
                    wspd = ms_convert(wind_spd_now, 'kt')
                    gust_spd = ms_convert(gust_now, 'kt')
                case 2:
                    wspd = ms_convert(wind_spd_now, 'mph')
                    gust_spd = ms_convert(gust_now, 'mph')
                case _:
                    wspd = wind_spd_now
                    gust_spd = gust_now
            win_dir = current_wind.get('deg')
        else: # note, this can be either int(0) or None; still works as intended
            wspd = wind_spd_now
            gust_spd = None
            win_dir = None

        # handle some filtering and the rest of the conversion here
        if wspd == 0:
            win_dir = None
        if (
            (
                current_clouds is not None
                and current_clouds < 30
            )
            or current_clouds is None
        ):
            ceiling = None
        match UNITS_WX:
            case 0:
                ceiling = meter_convert(ceiling, 'ft')
                current_visibility = meter_convert(current_visibility, 'mi')
                ceiling_elevation_unit = 'ft'
                visibility_unit = 'mi'
                wind_speed_unit = 'kt'
            case 2:
                dew_point = temp_convert(dew_point, 'c-f')
                ceiling = meter_convert(ceiling, 'ft')
                elevation = meter_convert(elevation, 'ft')
                current_visibility = meter_convert(current_visibility, 'mi')
                pressure_corrected = hPa_to_inHg(pressure_corrected)
                pressure_actual = hPa_to_inHg(pressure_actual)
                temp_unit = 'F'
                ceiling_elevation_unit = 'ft'
                visibility_unit = 'mi'
                pressure_unit = 'inHg'
                wind_speed_unit = 'mph'
            case _:
                current_visibility = meter_convert(current_visibility, 'km')

        main_logger.debug(f"Weather API call for \'{site_name}\' successful. Current weather conditions: "
                          f"\'{conditions_desc}\' at {temp_now:.1f} degrees. Response: {round(end * 1000, 1)}ms.")

        data = {
            'site_name': site_name,
            'condition': conditions,
            'condition_desc': conditions_desc,
            'temp': temp_now,
            'humidity': humidity,
            'dew_point': dew_point,
            'wind_speed': wspd,
            'wind_dir': win_dir,
            'wind_gust': gust_spd,
            'ceiling': ceiling,
            'cloudiness': current_clouds,
            'visibility': current_visibility,
            'elevation': elevation,
            'pressure': pressure_corrected,
            'pressure_raw': pressure_actual,
            'temp_unit': temp_unit,
            'wind_speed_unit': wind_speed_unit,
            'distance_unit': visibility_unit,
            'pressure_unit': pressure_unit,
            'ceiling_elevation_unit': ceiling_elevation_unit,
            'API_key': f'*****{OPENWEATHER_API_KEY[-5:]}',
            'response_time_ms': round(end * 1000, 1),
            'successful_calls': self.successful_calls,
            'failed_calls': self.failed_calls,
            'timestamp': timestamp,
        }

        WX_API_data = data.copy()

        return True

def systemd_watchdog() -> None:
    """ Thread that notifies the systemd watchdog when present. """
    main_logger.debug("systemd watchdog thread started.")
    while True:
        systemd_notify('WATCHDOG=1')
        time.sleep(SYSTEMD_WATCHDOG_SEC)

# ========== Display Superclass ============
# ==========================================

class Display(
    Animator
):
    """ Our Display driver. """
    """ Programmer's notes:
    Uses techniques from Colin Waddell's its-a-plane-python project (v1) but diverges significantly from his design.

    This Display class is a huge mess, but it works and its structure has not changed since v.0.8.0.
    On a Raspberry Pi Zero 2W and using rgbmatrix, it takes about 4 ms to generate each frame.
    Why is this class not broken out as its own module? Threading and global variables, basically. A rewrite at this point isn't worth it imho.
    Data to display is handled and parsed by `DisplayFeeder` while time-based elements like the clock are handled internally.
    Actual draw routines and shape primitives are also handled internally.

    Drawing to the display is done in parts and containerized by functionality; as individual data samples can change from loop to loop, it's more
    "efficient" and flexible to handle the drawing elements piecewise rather than as a whole "scene". This does make the overall logic handling harder,
    as at this point (v.8.1.0) there are 7 settings that influence the rendering of 4 main layouts, each with subvariations which rely on logic agreements between methods.
    Additionally during runtime, these layouts can switch between one another as required by other global runtime variables referenced outside of this class.
    Keeping track of how globals influence what each method does is one of the main sticking points in regards to adding or modifying the display layout.
    But realistically, the layout has been stable with the last major addition being v.6.0.0 and nothing in the forseeable future should change this in a significant way.
    (see the changelog of this class at the end of this docstring, I hope you like reading lore)

    Figure 1: The general display state flowchart

    ░░░░░░░░░░░░░░░░░                  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░
    ░   Clock (2)   ░ ◄──────────────► ░   Active Plane Display                                        ░
    ░░░░░░░░░░░░░░░░░                  ░            |                                                  ░
    Base Display Layout                ░            if        F ──► Default Journey -or (3)-           ░
                                       ░     ENHANCED_READOUT       Journey Plus (1)                   ░
                                       ░            |                  ▲                               ░
                                       ░           T|                  | depends on                    ░
                                       ░            |                  | ENHANCED_READOUT_AS_FALLBACK  ░
                                       ░            |                  ▼                               ░
                                       ░            └───────────► Enhanced Readout (1)                 ░
                                       ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░

    Key:
    Sublayouts that are chosen on startup:
        (1) The default layout or when SHOW_EVEN_MORE_INFO is enabled
        (2) The default or when CLOCK_CENTER_ROW_2ROWS is enabled
        (3) Default Journey or Journey Plus

    Notes:
    Essentially at every loop, all methods are called to draw to the display, but their ability to draw is mainly controlled
    by the global `active_plane_display`. Then, each section will draw their respective part, depending on what needs to be drawn
    and where, including positioning, what font to use, and what color. Look through each method as needed.

    Use the @Animator decorator to control both how often elements update along with associated logic evaluations.
    When using the decorator, the second (optional) argument specifies the offset for each element in the render queue such that
    when (global frame counter - offset) % frame duration == 0, the method will run (except for the first frame).
    Additional quirks: methods when requested to render on the same frame as another are rendered alphabetically, not
    in the order they are defined in the class. Hence why methods within this class will have a letter prefix before their name.
    Additionally, each method has their own internal frame counter `count` for each time they are run, incremented by `Animator`.
    If a method returns True, this resets that internal counter.

    Figure 2: Frame representation in relation to method order and arguments

    Frame ---->  0      1      2      3      4 ...
    a_func(1)    ░░░0░░░▒▒▒1▒▒▒░░░2░░░▒▒▒3▒▒▒
    ab_func(2,1) ░░░░░░░0░░░░░░▒▒▒▒▒▒▒1▒▒▒▒▒▒
    b_func(1)    ░░░0░░░▒▒▒1▒▒▒░░░2░░░▒▒▒3▒▒▒
    c_func(3,1)         ░░░░░░░░░░0░░░░░░░░░░
    ...

    Major additions/changes to this class (living document):
    - v.11.8.0: Finally better exit signal handling
    - v.11.7.0: Support new range stats for center row and add altitude change arrow
    - v.11.0.0: Adapted progress bar to handle new selection algorithm
    - v.9.6.0: Add support for weather information
    - v.8.2.1: More "flexible" attribute setting
    - v.8.2.0: Add support for additional rgbmatrix options for different setups
    - v.8.1.0: In JOURNEY_PLUS and with SHOW_EVEN_MORE_INFO, the Time/RSSI section now shows ground track instead
    - v.8.0.0: Add variable/adaptive frame rate
    - v.6.0.0: Implemented the scrolling/marquee (SHOW_EVEN_MORE_INFO), requiring font adapations and layout changes for ENHANCED_READOUT and JOURNEY_PLUS
    - v.3.4.0: Fully enable JOURNEY_PLUS
    - v.3.3.0: Responsiveness improvements
    - v.3.1.0: Add handling for ALTERNATIVE_FONT
    - v.3.0.0:
        - Depreciate old sunrise/sunset method and use CLOCK_CENTER_ROW
        - Enable printing of two lines in the Clock's center row
    - v.2.9.0:
        - Add progress bar for planes
        - Add exception handling for this class
    - v.2.2.0: Colors are no longer hardcoded
    - v.2.1.0: Rewrote callsign blink routine
    - v.2.0.0:
        - Add sunrise/sunset times or receiver stats to clock
        - Add brightness changing
        - Add callsign blinking
    - v.1.4.0: Introduced ENHANCED_READOUT
    - v.1.0.0: Baseline Release - "works good enough"
    - v.0.9.0: The Clock works
    - v.0.8.0: Borrow logic framework from Collin Waddell's `its-a-plane` project and lay groundwork for this class
    """
    def __init__(self, exit_handler: threading.Event):

        # Setup Display
        options = RGBMatrixOptions()
        # valid options: https://github.com/hzeller/rpi-rgb-led-matrix/blob/master/include/led-matrix.h
        if not (FG_icon := Path(CURRENT_DIR, "web-app", "static", "favicon.ico")).exists():
            FG_icon = None
        valid_attr = [elem for elem in dir(options) if not elem.startswith('__')]
        attribute_assignment = {
            'hardware_mapping': (
                ADV_LED_HARDWARE_MAPPING
                if ADV_LED_HARDWARE_MAPPING
                else (
                    "adafruit-hat-pwm"
                    if HAT_PWM_ENABLED
                    else "adafruit-hat"
                )
            ),
            'disable_hardware_pulsing': (
                ADV_LED_DISABLE_HARDWARE_PULSING
                if ADV_LED_DISABLE_HARDWARE_PULSING
                else (False if HAT_PWM_ENABLED else True)
            ),
            'rows': RGB_ROWS,
            'cols': RGB_COLS,
            'chain_length': 1,
            'parallel': 1,
            'rp1_pio': 1, # on RPi5, offload the physical display rendering to the southbridge (almost 0 CPU use!)
            'row_address_type': ADV_LED_ROW_ADDRESS_TYPE,
            'multiplexing': ADV_LED_MULTIPLEXING,
            'brightness': BRIGHTNESS, # initial brightness, this can change at runtime
            'pwm_lsb_nanoseconds': ADV_LED_PWM_LSB,
            'led_rgb_sequence': ADV_LED_RGB_SEQUENCE,
            'pixel_mapper_config': (
                ADV_LED_PIXEL_MAPPER_CONFIG
                if ADV_LED_PIXEL_MAPPER_CONFIG
                else ('Rotate:180' if DISPLAY_ROTATE else '')
            ),
            'show_refresh_rate': 0,
            'pwm_bits': LED_PWM_BITS,
            'gpio_slowdown': GPIO_SLOWDOWN,
            'scan_mode': ADV_LED_SCAN_MODE,
            'inverse_colors': ADV_LED_INVERSE_COLORS,
            'panel_type': ADV_LED_PANEL_TYPE,
            'limit_refresh_rate_hz': ADV_LED_LIMIT_REFRESH_RATE,
            'disable_busy_waiting': ADV_LED_DISABLE_BUSY_WAITING,
            'pwm_dither_bits': ADV_LED_PWM_DITHER_BITS,
            # setting the next option to True affects our ability to write to our stats file if set and present
            # this bug took awhile to figure out, lmao
            'drop_privileges': False if (flyby_stats_present or WRITE_STATE) else True,
            'emulator_title': f"FlightGazer {VERSION.split(' --- ')[0]} - Emulated", # for RGBMatrixEmulator >=v0.13.5
            'icon_path': FG_icon, # for RGBMatrixEmulator >=v0.13.5
        }
        for attr in valid_attr:
            try:
                setattr(options, attr, attribute_assignment[attr])
            except KeyError:
                pass
            except Exception:
                main_logger.debug(f"Failed to set attribute \'{attr}\' for display.")
        self.matrix = RGBMatrix(options=options)

        self.exit_signal = exit_handler

        # Setup canvas
        self.canvas = self.matrix.CreateFrameCanvas()
        self.canvas.Clear()

        # Data to watch
        """ The below is absolutely important; all scenes look at this property to control their visibility. """
        self.active_plane_display = active_plane_display
        self._last_active_state = False

        # Set up previous-data buffers for *all* elements that change their value
        self.time_now = datetime.datetime.now()
        # clock elements
        self._last_time = None
        self._last_date = None
        self._last_day = None
        self._last_seconds = None
        self._last_ampm = None
        # idle stats
        self._last_flybys = None
        self._last_track = None
        self._last_range = None
        # idle stats 2 (clock center row)
        self._last_row1_data = None
        self._last_row2_data = None
        # active stats (plane info)
        self._last_callsign = None
        self._last_origin = None
        self._last_destination = None
        self._last_flighttime = None
        self._last_altitude = None
        self._last_speed = None
        self._last_distance = None
        self._last_country = None
        self._last_activeplanes = None
        self._last_latitude = None
        self._last_longitude = None
        self._last_groundtrack = None
        self._last_vertspeed = None
        self._last_rssi = None
        self._last_switch_progress_bar = None
        self._last_journey_plus_row = None
        self._last_uat_indicator = None
        self._last_vertspeed_arrow = None
        # brightness control
        self._last_brightness = self.matrix.brightness
        # blinker variables for callsign (see `callsign_blinker()`)
        self._callsign_is_blanked = False
        self._callsign_blinker_cache = None
        self._callsign_blinker_cache_last = None
        self._callsign_frame_decrement = None
        # marquee control
        self._last_hexID = None
        self._last_marquee_str = None
        self._last_marquee_pos = None
        self._marquee_pos = 1
        self._marquee_init_decrement = None
        # additional progress bar logic
        self._focus_plane_next_switch = 0
        self._focus_plane_switch_delta = 0

        # switch between ENHANCED_READOUT and normal readout
        self._enhanced_readout_last = ENHANCED_READOUT_INIT

        # Initialize animator
        super().__init__(self.exit_signal)

        # Overwrite any default settings from Animator
        self.framerate = 10
        self.delay = 1 / self.framerate
        self._last_framerate = self.framerate

        # Error control: count how many times something broke in here
        self.itbroke_count = 0

    # Control display "responsiveness" (how often each function should update, in frames)
    base_refresh_speed = 1 # math.ceil(frames.PER_SECOND * 0.1)

    def draw_square(self, x0:int, y0:int, x1:int, y1:int, color):
        for x in range(x0, x1):
            _ = graphics.DrawLine(self.canvas, x, y0, x, y1, color)

    def reinit(self):
        """ Note: this does not reset all attributes """
        self._last_time = None
        self._last_date = None
        self._last_day = None
        self._last_seconds = None
        self._last_ampm = None
        self._last_flybys = None
        self._last_track = None
        self._last_range = None
        self._last_row1_data = None
        self._last_row2_data = None
        self._last_callsign = None
        self._last_origin = None
        self._last_destination = None
        self._last_flighttime = None
        self._last_altitude = None
        self._last_speed = None
        self._last_distance = None
        self._last_country = None
        self._last_activeplanes = None
        self._last_latitude = None
        self._last_longitude = None
        self._last_groundtrack = None
        self._last_vertspeed = None
        self._last_rssi = None
        self._last_switch_progress_bar = None
        self._last_journey_plus_row = None
        self._last_uat_indicator = None
        self._callsign_is_blanked = False
        self._callsign_blinker_cache = None
        self._callsign_blinker_cache_last = None
        self._callsign_frame_decrement = None
        self._last_vertspeed_arrow = None

    @Animator.KeyFrame.add(0)
    def a_clear_screen(self):
        # First operation after a screen reset
        self.canvas.Clear()

    """ Watches when we need to switch to active plane display or if ENHANCED_READOUT changes.
    Also controls the frame rate. """
    @Animator.KeyFrame.add(1)
    def aa_scene_switch(self, count):
        def adaptive_speed(frame_rate: int|float, avg_frame_time: float) -> float:
            """ Try to adjust sleep time per frame to match targeted `frame_rate` based on given
            `avg_frame_time` (in seconds). Returns time in seconds.
            If the desired frame rate can't be achieved with the given frame time,
            returns a minimum time of 1/5th the estimated frame time
            (eg. if frame rate is 25, returns 0.04 * 0.2 = 0.008).
            This is to give the other threads a chance to use the GIL. """
            period = 1 / frame_rate
            if avg_frame_time is None or avg_frame_time == 0:
                return period
            if (remaining := period - avg_frame_time) < (period * 0.2):
                return period * 0.2
            else:
                return remaining

        if self._last_active_state != active_plane_display:
            self.active_plane_display = active_plane_display
            self.reset_scene()
        self._last_active_state = self.active_plane_display
        # in case this switches
        if self._enhanced_readout_last != ENHANCED_READOUT:
            self.reinit()
            self.reset_scene()
        self._enhanced_readout_last = ENHANCED_READOUT
        if (self.active_plane_display
            and (self._enhanced_readout_last
                 or (JOURNEY_PLUS and not self._enhanced_readout_last)
            )
            and SHOW_EVEN_MORE_INFO
        ):
            self._last_framerate = self.framerate
            self.framerate = SCROLLING_SPEED
            self.delay = adaptive_speed(self.framerate, process_time[3] / 1000)
        else:
            self._last_framerate = self.framerate
            self.framerate = 10
            self.delay = adaptive_speed(self.framerate, process_time[3] / 1000)
        return True

    """ Blink the callsign upon plane change or if active plane display starts """
    @Animator.KeyFrame.add(1) # animation is tied to the refresh rate
    def b_callsign_blinker(self, count):
        half_cycle_time: float = 0.5 # in seconds
        frame_count_per_sec = self.framerate
        switch_after_these_many_frames = int(round(frame_count_per_sec * half_cycle_time, 0))
        times_to_blink: int = 5
        # (times_to_blink * 2) gives us a full cycle in regards to frames
        frame_decrement_init = int(switch_after_these_many_frames * (times_to_blink * 2))

        def reinit():
            self._callsign_frame_decrement = frame_decrement_init
            self._callsign_is_blanked = False

        if (
            self._callsign_frame_decrement is None
            or (not self.active_plane_display or not focus_plane)
        ):
            # reset the decrementer if we haven't initialized it yet or plane display is off
            reinit()
            self._callsign_blinker_cache_last = None
            return True
        self._callsign_blinker_cache = focus_plane_stats['ID'] # get current hex ID at this loop
        # if the callsign changed after we're done blinking (decrement == 0) and active plane display is still true
        if (
            self._callsign_blinker_cache_last is not None
            and self._callsign_blinker_cache_last != self._callsign_blinker_cache
            or self.framerate != self._last_framerate
        ):
            reinit()
        if self._callsign_frame_decrement == 0: # stop the blinking
            self._callsign_is_blanked = False
            return True
        if self._callsign_frame_decrement % switch_after_these_many_frames == 0:
            self._callsign_is_blanked = not self._callsign_is_blanked # the actual "blink"
        self._callsign_frame_decrement -= 1
        self._callsign_blinker_cache_last = self._callsign_blinker_cache # move this loop's cache to another cache to check at a later time
        return False

    # =========== Clock Elements =============
    # ========================================

    """ Clock polling """
    @Animator.KeyFrame.add(1)
    def ba_clock_poller(self, count):
        if self.active_plane_display:
            return True

        self.time_now = datetime.datetime.now()
        return True

    """ Seconds """
    @Animator.KeyFrame.add(base_refresh_speed)
    def c_second(self, count):
        if self.active_plane_display:
            self._last_seconds = None
            return True
        SECONDS_FONT = fonts.smallest_alt if ALTERNATIVE_FONT else fonts.smallest
        SECONDS_POSITION = (41, 12) if not CLOCK_24HR else (46, 12)
        SECONDS_COLOR = colors.seconds_color

        current_timesec = self.time_now.strftime("%S")

        # Only draw if seconds needs to be updated
        if self._last_seconds != current_timesec:
            # Undraw last seconds if different from current
            if self._last_seconds is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    SECONDS_FONT,
                    SECONDS_POSITION[0],
                    SECONDS_POSITION[1],
                    colors.BLACK,
                    self._last_seconds,
                )

            self._last_seconds = current_timesec

            # Draw seconds
            _ = graphics.DrawText(
                self.canvas,
                SECONDS_FONT,
                SECONDS_POSITION[0],
                SECONDS_POSITION[1],
                SECONDS_COLOR,
                current_timesec,
            )
            return True
        return False

    """ Hour and minute """
    @Animator.KeyFrame.add(base_refresh_speed)
    def d_clock(self, count):
        if self.active_plane_display:
            self._last_time = None
            return True
        CLOCK_FONT = fonts.large_bold
        CLOCK_POSITION = (1, 12) if not CLOCK_24HR else (6, 12)
        CLOCK_COLOR = colors.clock_color

        if not CLOCK_24HR:
            current_time = self.time_now.strftime("%I:%M")
            current_time = current_time[0].replace("0", " ", 1) + current_time[1:] # replace leading zero
        else:
            current_time = self.time_now.strftime("%H:%M")

        # Only draw if time needs updating
        if self._last_time != current_time:
            # Undraw last time if different from current
            if self._last_time is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    CLOCK_FONT,
                    CLOCK_POSITION[0],
                    CLOCK_POSITION[1],
                    colors.BLACK,
                    self._last_time,
                )

            self._last_time = current_time

            # Draw Time
            _ = graphics.DrawText(
                self.canvas,
                CLOCK_FONT,
                CLOCK_POSITION[0],
                CLOCK_POSITION[1],
                CLOCK_COLOR,
                current_time,
            )
            return True
        return False

    """ AM/PM Indicator """
    @Animator.KeyFrame.add(base_refresh_speed)
    def e_ampm(self, count):
        if self.active_plane_display or CLOCK_24HR:
            self._last_ampm = None
            return True
        AMPM_COLOR = colors.am_pm_color
        AMPM_FONT = fonts.smallest_alt if ALTERNATIVE_FONT else fonts.smallest
        AMPM_POSITION = (41, 6)
        current_ampm = self.time_now.strftime("%p")

        # You should be seeing a pattern at this point (see `c_second()` and `d_clock()`)
        if self._last_ampm != current_ampm:
            if self._last_ampm is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    AMPM_FONT,
                    AMPM_POSITION[0],
                    AMPM_POSITION[1],
                    colors.BLACK,
                    self._last_ampm,
                )

            self._last_ampm = current_ampm

            _ = graphics.DrawText(
                self.canvas,
                AMPM_FONT,
                AMPM_POSITION[0],
                AMPM_POSITION[1],
                AMPM_COLOR,
                current_ampm,
            )
            return True
        return False

    """ Day of the week """
    @Animator.KeyFrame.add(base_refresh_speed)
    def f_day(self, count):
        if self.active_plane_display:
            self._last_day = None
            return True
        DAY_COLOR = colors.day_of_week_color
        DAY_FONT = fonts.smallest_alt if ALTERNATIVE_FONT else fonts.smallest
        DAY_POSITION = (51, 6)
        current_day = strip_accents(
            self.time_now.strftime("%a")[:3],
            skip_fallback=True).upper()
        if not current_day.isascii(): # possible if locale returns a string that can't be rendered to ascii
            current_day = f"D-{self.time_now.weekday()}"

        if self._last_day != current_day:
            if self._last_day is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    DAY_FONT,
                    DAY_POSITION[0],
                    DAY_POSITION[1],
                    colors.BLACK,
                    self._last_day,
                )

            self._last_day = current_day

            _ = graphics.DrawText(
                self.canvas,
                DAY_FONT,
                DAY_POSITION[0],
                DAY_POSITION[1],
                DAY_COLOR,
                current_day,
            )
            return True
        return False

    """ Date """
    @Animator.KeyFrame.add(base_refresh_speed)
    def g_date(self, count):
        if self.active_plane_display:
            self._last_date = None
            return True
        DATE_COLOR = colors.date_color
        DATE_FONT = fonts.smallest_alt if ALTERNATIVE_FONT else fonts.smallest
        DATE_POSITION = (55, 12)
        current_date = self.time_now.strftime("%d")

        if self._last_date != current_date:
            if self._last_date is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    DATE_FONT,
                    DATE_POSITION[0],
                    DATE_POSITION[1],
                    colors.BLACK,
                    self._last_date,
                )

            self._last_date = current_date

            _ = graphics.DrawText(
                self.canvas,
                DATE_FONT,
                DATE_POSITION[0],
                DATE_POSITION[1],
                DATE_COLOR,
                current_date,
            )
            return True
        return False

    # ========= Idle Stats Elements ==========
    # ========================================
    """ Static text """
    @Animator.KeyFrame.add(base_refresh_speed)
    def h_idle_header(self, count):
        if self.active_plane_display: return True
        small_font_style = fonts.smallest_alt if ALTERNATIVE_FONT else fonts.smallest
        HEADER_TEXT_FONT = small_font_style if not CLOCK_CENTER_ROW_2ROWS else fonts.microscopic
        FLYBY_TEXT = "FLYBY" if not NOFILTER_MODE else "FLGTS"
        FLYBY_HEADING_COLOR = colors.flyby_header_color
        TRACK_HEADING_COLOR = colors.track_header_color
        RANGE_HEADING_COLOR = colors.range_header_color
        IDLE_TEXT_Y = 25
        _ = graphics.DrawText(
            self.canvas,
            HEADER_TEXT_FONT,
            1,
            IDLE_TEXT_Y,
            FLYBY_HEADING_COLOR,
            FLYBY_TEXT,
        )
        _ = graphics.DrawText(
            self.canvas,
            HEADER_TEXT_FONT,
            24,
            IDLE_TEXT_Y,
            TRACK_HEADING_COLOR,
            "TRKG",
        )
        _ = graphics.DrawText(
            self.canvas,
            HEADER_TEXT_FONT,
            45,
            IDLE_TEXT_Y,
            RANGE_HEADING_COLOR,
            "RNGE",
        )
        return True

    """ Our idle stats readout """
    @Animator.KeyFrame.add(base_refresh_speed)
    def i_stats_readout(self, count):
        if self.active_plane_display:
            self._last_flybys = None
            self._last_track = None
            self._last_range = None
            return True
        STATS_TEXT_FONT = fonts.small
        FLYBY_TEXT_COLOR = colors.flyby_color
        TRACK_TEXT_COLOR = colors.track_color
        RANGE_TEXT_COLOR = colors.range_color
        READOUT_TEXT_Y = 31
        FLYBY_X_POS = 1
        TRACK_X_POS = 24
        RANGE_X_POS = 45
        return_flag = False

        flybys_now = idle_data.get('Flybys', "N/A")
        tracking_now = idle_data.get('Track', "N/A")
        range_now = idle_data.get('Range', "N/A")

        if self._last_flybys != flybys_now:
            if self._last_flybys is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    STATS_TEXT_FONT,
                    FLYBY_X_POS,
                    READOUT_TEXT_Y,
                    colors.BLACK,
                    self._last_flybys,
                )

            self._last_flybys = flybys_now

            _ = graphics.DrawText(
                self.canvas,
                STATS_TEXT_FONT,
                FLYBY_X_POS,
                READOUT_TEXT_Y,
                FLYBY_TEXT_COLOR,
                flybys_now,
            )
            return_flag = True

        if self._last_track != tracking_now:
            if self._last_track is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    STATS_TEXT_FONT,
                    TRACK_X_POS,
                    READOUT_TEXT_Y,
                    colors.BLACK,
                    self._last_track,
                )

            self._last_track = tracking_now

            _ = graphics.DrawText(
                self.canvas,
                STATS_TEXT_FONT,
                TRACK_X_POS,
                READOUT_TEXT_Y,
                TRACK_TEXT_COLOR,
                tracking_now,
            )
            return_flag = True

        if self._last_range != range_now:
            if self._last_range is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    STATS_TEXT_FONT,
                    RANGE_X_POS,
                    READOUT_TEXT_Y,
                    colors.BLACK,
                    self._last_range,
                )

            self._last_range = range_now

            _ = graphics.DrawText(
                self.canvas,
                STATS_TEXT_FONT,
                RANGE_X_POS,
                READOUT_TEXT_Y,
                RANGE_TEXT_COLOR,
                range_now,
            )
            return_flag = True

        return return_flag

    """ Idle Stats 2: Clock center row """
    @Animator.KeyFrame.add(base_refresh_speed)
    def j_idle_stats_2(self, count):
        if self.active_plane_display or not CLOCK_CENTER_ENABLED:
            self._last_row1_data = None
            self._last_row2_data = None
            return True
        return_flag = False

        def center_align(text_len:int) -> int:
            """ Center aligns text based on its length across the screen """
            if text_len >= 16:
                return 1
            elif text_len == 0 or text_len == 1:
                return 31
            else:
                # font is monospaced and each glyph is 4 pixels wide
                return (30 - ((text_len - 1) * 2))

        small_font_style = fonts.smallest_alt if ALTERNATIVE_FONT else fonts.smallest
        ROW1_FONT = small_font_style if not CLOCK_CENTER_ROW_2ROWS else fonts.microscopic
        ROW_2_FONT = fonts.microscopic
        ROW1_COLOR = colors.center_row1_color
        ROW2_COLOR = colors.center_row2_color
        ROW1_Y = 18 if not CLOCK_CENTER_ROW_2ROWS else 16
        ROW2_Y = 20

        sunrise_sunset_now = idle_data_2.get('SunriseSunset', "▲--:-- ▼--:--")
        receiver_stats_now = idle_data_2.get('ReceiverStats', "G --- N --- L--")
        calendar_info_now = 'CALENDAR'
        wx1_now = idle_data_2.get('WX_1', 'NO WEATHER DATA')
        wx2_now = idle_data_2.get('WX_2', 'NO WEATHER DATA')
        range_stats_now = idle_data_2.get('RangeStats', 'Avg: 0.0 Max:  0')
        if CLOCK_CENTER_ROW['ROW1'] == 3 or CLOCK_CENTER_ROW['ROW2'] == 3:
            month_name = strip_accents(
                self.time_now.strftime('%b')[:3],
                skip_fallback=True
            )
            if not month_name.isascii():
                month_name = self.time_now.strftime('M%m')
            if CLOCK_CENTER_ROW_2ROWS:
                calendar_info_now = month_name.upper() + self.time_now.strftime(' WK%V D%j')
            else:
                calendar_info_now = month_name + self.time_now.strftime(' wk%V d%j')

        match CLOCK_CENTER_ROW['ROW1']:
            case 1:
                row1_data = sunrise_sunset_now
            case 2:
                row1_data = receiver_stats_now
            case 3:
                row1_data = calendar_info_now
            case 4:
                row1_data = wx1_now
            case 5:
                row1_data = wx2_now
            case 6:
                row1_data = range_stats_now
            case _:
                row1_data = ""
        match CLOCK_CENTER_ROW['ROW2']:
            case 1:
                row2_data = sunrise_sunset_now
            case 2:
                row2_data = receiver_stats_now
            case 3:
                row2_data = calendar_info_now
            case 4:
                row2_data = wx1_now
            case 5:
                row2_data = wx2_now
            case 6:
                row2_data = range_stats_now
            case _:
                row2_data = ""

        if self._last_row1_data != row1_data:
            if self._last_row1_data is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    ROW1_FONT,
                    center_align(len(self._last_row1_data)),
                    ROW1_Y,
                    colors.BLACK,
                    self._last_row1_data,
                )
            self._last_row1_data = row1_data

            _ = graphics.DrawText(
                self.canvas,
                ROW1_FONT,
                center_align(len(row1_data)),
                ROW1_Y,
                ROW1_COLOR,
                row1_data,
            )
            return_flag = True

        if CLOCK_CENTER_ROW_2ROWS and self._last_row2_data != row2_data:
            if self._last_row2_data is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    ROW_2_FONT,
                    center_align(len(self._last_row2_data)),
                    ROW2_Y,
                    colors.BLACK,
                    self._last_row2_data,
                )
            self._last_row2_data = row2_data

            _ = graphics.DrawText(
                self.canvas,
                ROW_2_FONT,
                center_align(len(row2_data)),
                ROW2_Y,
                ROW2_COLOR,
                row2_data,
            )
            return_flag = True

        return return_flag

    # ======== Active Plane Readout ==========
    # ========================================
    """ Header information: Callsign, Distance, Country, UAT indicator """
    @Animator.KeyFrame.add(base_refresh_speed)
    def k_top_header(self, count):
        if not self.active_plane_display:
            self._last_callsign = None
            self._last_distance = None
            self._last_country = None
            self._last_uat_indicator = None
            return True
        TOP_HEADER_FONT = fonts.smallest_alt if ALTERNATIVE_FONT else fonts.smallest
        CALLSIGN_COLOR = colors.callsign_color
        DISTANCE_COLOR = colors.distance_color
        COUNTRY_COLOR = colors.country_color
        UAT_INDICATOR_COLOR = colors.uat_indicator_color
        BASELINE_Y = 6
        CALLSIGN_X_POS = 1
        DISTANCE_X_POS = 35
        COUNTRY_X_POS = 56
        UAT_INDICATOR_POS = (33, 1)
        return_flag = False

        # special case: if the current plane has declared an emergency, override
        # the callsign color to red. Recall `self._callsign_blinker_cache` is
        # the current ID at this frame
        if (
            tracking_distress_call
            and tracking_distress_call == self._callsign_blinker_cache
        ):
            CALLSIGN_COLOR = colors.RED

        # we want to blink this text
        if not self._callsign_is_blanked:
            callsign_now = active_data.get('Callsign', "")
        else:
            callsign_now = ""
        distance_now = active_data.get('Distance', "  N/A")
        country_now = active_data.get('Country', "??")
        uat_indicator_now = active_data.get('is_UAT', False)

        def draw_pixel(canvas, x:int, y:int, color):
            """ Draw a single pixel on the canvas """
            canvas.SetPixel(
                x,
                y,
                color.red,
                color.green,
                color.blue,
            )

        if self._last_callsign != callsign_now:
            if self._last_callsign is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    fonts.smallest_alt,
                    CALLSIGN_X_POS,
                    BASELINE_Y,
                    colors.BLACK,
                    self._last_callsign
                )
            self._last_callsign = callsign_now

            _ = graphics.DrawText(
                self.canvas,
                fonts.smallest_alt,
                CALLSIGN_X_POS,
                BASELINE_Y,
                CALLSIGN_COLOR,
                callsign_now
            )
            return_flag = True

        if self._last_distance != distance_now:
            if self._last_distance is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    TOP_HEADER_FONT,
                    DISTANCE_X_POS,
                    BASELINE_Y,
                    colors.BLACK,
                    self._last_distance
                )
            self._last_distance = distance_now

            _ = graphics.DrawText(
                self.canvas,
                TOP_HEADER_FONT,
                DISTANCE_X_POS,
                BASELINE_Y,
                DISTANCE_COLOR,
                distance_now
            )
            return_flag = True

        if self._last_country != country_now:
            if self._last_country is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    TOP_HEADER_FONT,
                    COUNTRY_X_POS,
                    BASELINE_Y,
                    colors.BLACK,
                    self._last_country
                )
            self._last_country = country_now

            _ = graphics.DrawText(
                self.canvas,
                TOP_HEADER_FONT,
                COUNTRY_X_POS,
                BASELINE_Y,
                COUNTRY_COLOR,
                country_now
            )
            return_flag = True

        if self._last_uat_indicator != uat_indicator_now:
            if self._last_uat_indicator is not None:
                draw_pixel(
                    self.canvas,
                    UAT_INDICATOR_POS[0],
                    UAT_INDICATOR_POS[1],
                    colors.BLACK
                )
            self._last_uat_indicator = uat_indicator_now

            if uat_indicator_now:
                draw_pixel(
                    self.canvas,
                    UAT_INDICATOR_POS[0],
                    UAT_INDICATOR_POS[1],
                    UAT_INDICATOR_COLOR
                )
            else:
                draw_pixel(
                    self.canvas,
                    UAT_INDICATOR_POS[0],
                    UAT_INDICATOR_POS[1],
                    colors.BLACK
                )
            return_flag = True

        return return_flag

    """ Our journey indicator (origin and destination) """
    @Animator.KeyFrame.add(base_refresh_speed)
    def l_journey(self, count):
        if not self.active_plane_display or ENHANCED_READOUT:
            self._last_origin = None
            self._last_destination = None
            return True
        return_flag = False

        def journey_arrow(canvas, x:int, y:int, width:int, height:int, color):
            ARROW_POINT_POSITION = (x, y)
            ARROW_WIDTH = width
            ARROW_HEIGHT = height
            ARROW_COLOR = color

            # Black area before arrow
            self.draw_square(
                ARROW_POINT_POSITION[0] - ARROW_WIDTH,
                ARROW_POINT_POSITION[1] - (ARROW_HEIGHT // 2),
                ARROW_POINT_POSITION[0],
                ARROW_POINT_POSITION[1] + (ARROW_HEIGHT // 2),
                colors.BLACK,
            )

            # Starting positions for filled in arrow
            x = ARROW_POINT_POSITION[0] - ARROW_WIDTH
            y1 = ARROW_POINT_POSITION[1] - (ARROW_HEIGHT // 2)
            y2 = ARROW_POINT_POSITION[1] + (ARROW_HEIGHT // 2)

            # Tip of arrow
            canvas.SetPixel(
                ARROW_POINT_POSITION[0],
                ARROW_POINT_POSITION[1],
                ARROW_COLOR.red,
                ARROW_COLOR.green,
                ARROW_COLOR.blue,
            )

            # Draw using columns
            for col in range(0, ARROW_WIDTH):
                graphics.DrawLine(
                    canvas,
                    x,
                    y1,
                    x,
                    y2,
                    ARROW_COLOR,
                )

                # Calculate next column's data
                x += 1
                y1 += 1
                y2 -= 1

        # array of constants, depending on if `JOURNEY_PLUS` is enabled
        if not JOURNEY_PLUS:
            CONSTANTS = {
                'y_baseline': 18,
                'origin_x_pos': 3,
                'destination_x_pos': 37,
                'arrow_x': 33,
                'arrow_y': 13,
                'arrow_w': 4,
                'arrow_h': 8,
                'bbox_x_start': 0,
                'bbox_x_end': 62,
                'bbox_y_height': 10
            }
        else:
            CONSTANTS = {
                'y_baseline': 16,
                 'origin_x_pos': 1,
                 'destination_x_pos': 24,
                 'arrow_x': 22,
                 'arrow_y': 11,
                 'arrow_w': 3,
                 'arrow_h': 7,
                 'bbox_x_start': 0,
                 'bbox_x_end': 41,
                 'bbox_y_height': 9
            }

        JOURNEY_Y_BASELINE = CONSTANTS['y_baseline']
        ORIGIN_X_POS = CONSTANTS['origin_x_pos']
        DESTINATION_X_POS = CONSTANTS['destination_x_pos']
        ORIGIN_COLOR = colors.origin_color
        DESTINATION_COLOR = colors.destination_color
        ARROW_COLOR = colors.arrow_color

        origin_now = active_data.get('Origin', "---")
        destination_now = active_data.get('Destination', "---")

        # Undraw method
        # Note this is different than the other methods as we just black out the area instead
        # of undrawing the text. Additionally, we just continually draw to the canvas
        # every time this function is run because it's simpler that way.
        # Additional note: we add a 1 pixel offset to the top and bottom
        if self._last_origin != origin_now or self._last_destination != destination_now:
            if self._last_origin is not None or self._last_destination is not None:
                self.draw_square(
                    CONSTANTS['bbox_x_start'],
                    JOURNEY_Y_BASELINE, # recall: a higher y-value means lower on the display
                    CONSTANTS['bbox_x_end'],
                    JOURNEY_Y_BASELINE - CONSTANTS['bbox_y_height'] - 1,
                    colors.BLACK
                )
            return_flag = True

        # store our current data for readout in the future
        self._last_origin = origin_now
        self._last_destination = destination_now

        # Draw our arrow
        journey_arrow(
            self.canvas,
            CONSTANTS['arrow_x'],
            CONSTANTS['arrow_y'],
            CONSTANTS['arrow_w'],
            CONSTANTS['arrow_h'],
            ARROW_COLOR
        )

        origin_len = len(origin_now)
        destination_len = len(destination_now)
        if not JOURNEY_PLUS:
            # Draw origin; adjust font for all anticipated string lengths
            if origin_len <= 3:
                _ = graphics.DrawText(
                    self.canvas,
                    fonts.large_bold,
                    ORIGIN_X_POS,
                    JOURNEY_Y_BASELINE,
                    ORIGIN_COLOR,
                    origin_now
                )
            elif origin_len == 4:
                _ = graphics.DrawText(
                    self.canvas,
                    fonts.regularplus,
                    ORIGIN_X_POS,
                    JOURNEY_Y_BASELINE,
                    ORIGIN_COLOR,
                    origin_now
                )
            elif origin_len > 4:
                _ = graphics.DrawText(
                    self.canvas,
                    fonts.small,
                    ORIGIN_X_POS,
                    JOURNEY_Y_BASELINE,
                    ORIGIN_COLOR,
                    origin_now
                )

            # Draw destination; do the same approach as above
            if destination_len <= 3:
                _ = graphics.DrawText(
                    self.canvas,
                    fonts.large_bold,
                    DESTINATION_X_POS,
                    JOURNEY_Y_BASELINE,
                    DESTINATION_COLOR,
                    destination_now
                )
            elif destination_len == 4:
                _ = graphics.DrawText(
                    self.canvas,
                    fonts.regularplus,
                    DESTINATION_X_POS,
                    JOURNEY_Y_BASELINE,
                    DESTINATION_COLOR,
                    destination_now
                )
            elif destination_len > 4:
                _ = graphics.DrawText(
                    self.canvas,
                    fonts.small,
                    DESTINATION_X_POS,
                    JOURNEY_Y_BASELINE,
                    DESTINATION_COLOR,
                    destination_now
                )

        else:
            if origin_len <= 3:
                _ = graphics.DrawText(
                    self.canvas,
                    fonts.regularplus,
                    ORIGIN_X_POS,
                    JOURNEY_Y_BASELINE,
                    ORIGIN_COLOR,
                    origin_now
                )
            elif origin_len == 4:
                _ = graphics.DrawText(
                    self.canvas,
                    fonts.smallest_alt,
                    ORIGIN_X_POS + 1,
                    JOURNEY_Y_BASELINE - 2,
                    ORIGIN_COLOR,
                    origin_now
                )
            elif origin_len > 4:
                # we are able to do some jank here because we don't have to deal
                # with the same kind of undraw routines used in other functions.
                # This is to handle the rare edge case when the API results give us
                # a coordinate instead of an IATA code, so we write text on two lines
                _ = graphics.DrawText(
                    self.canvas,
                    fonts.smallest_alt,
                    ORIGIN_X_POS + 1,
                    JOURNEY_Y_BASELINE - 4,
                    ORIGIN_COLOR,
                    origin_now[:4]
                )
                _ = graphics.DrawText(
                    self.canvas,
                    fonts.smallest_alt,
                    ORIGIN_X_POS + 1,
                    JOURNEY_Y_BASELINE + 1,
                    ORIGIN_COLOR,
                    origin_now[4:8]
                )

            if destination_len <= 3:
                _ = graphics.DrawText(
                    self.canvas,
                    fonts.regularplus,
                    DESTINATION_X_POS,
                    JOURNEY_Y_BASELINE,
                    DESTINATION_COLOR,
                    destination_now
                )
            elif destination_len == 4:
                _ = graphics.DrawText(
                    self.canvas,
                    fonts.smallest_alt,
                    DESTINATION_X_POS,
                    JOURNEY_Y_BASELINE - 2,
                    DESTINATION_COLOR,
                    destination_now
                )
            elif destination_len > 4:
                _ = graphics.DrawText(
                    self.canvas,
                    fonts.smallest_alt,
                    DESTINATION_X_POS,
                    JOURNEY_Y_BASELINE - 4,
                    DESTINATION_COLOR,
                    destination_now[:4]
                )
                _ = graphics.DrawText(
                    self.canvas,
                    fonts.smallest_alt,
                    DESTINATION_X_POS,
                    JOURNEY_Y_BASELINE + 1,
                    DESTINATION_COLOR,
                    destination_now[4:8]
                )

        return return_flag

    """ Journey Plus: Relocate the flight time and add additional info like Enhanced Readout """
    @Animator.KeyFrame.add(base_refresh_speed)
    def ll_journeyplus(self, count): # Love Live?
        """ This function is different because we go against the adage that `DisplayFeeder` should be doing
        most of the formatting work. Instead of having to add more functionality to it, we just
        reuse the results to enable functionality for `JOURNEY_PLUS`. """
        if not self.active_plane_display or not JOURNEY_PLUS or ENHANCED_READOUT:
            self._last_journey_plus_row = None
            return True
        return_flag = False

        TIME_HEADER_POS = (47, 10)
        # TIME_READOUT_X controlled by a function that right-aligns it
        TIME_READOUT_Y = 16
        CENTER_READOUT_POS = (2, 21)
        TIME_READOUT_FONT = fonts.small
        CENTER_READOUT_FONT = fonts.extrasmall
        TIME_HEADER_COLOR = colors.time_header_color
        TIME_READOUT_COLOR = colors.time_readout_color
        CENTER_READOUT_COLOR = colors.center_readout_color

        def right_align(string: str) -> int:
            """ special case to align-right the time output """
            length_s = len(string)
            if length_s <= 3: return 48
            if length_s == 4: return 46
            elif length_s >= 5: return 41

        flighttime_now: str = active_data.get('FlightTime', '---')
        # undo the formatting done by `strfdelta()`
        # 0h00m -> 0:00
        if not flighttime_now.startswith("-"): # recall the filler text: "---"
            ft_split = flighttime_now.split('h')
            flighttime = []
            flighttime.append(ft_split[0])
            flighttime.append(":")
            flighttime.append(ft_split[1][:-1])
            flighttime_text = "".join(flighttime)
        else:
            flighttime_text = "---"

        groundtrack_now: str = active_data.get('Track', "T▲0°")
        vertspeed_now: str = active_data.get('VertSpeed', "V 0")
        center_row = []
        center_row.append(groundtrack_now.ljust(6))
        center_row.append(vertspeed_now.ljust(6))
        center_row_text = "".join(center_row)

        # time header, no need to update
        _ = graphics.DrawText(
            self.canvas,
            fonts.microscopic,
            TIME_HEADER_POS[0],
            TIME_HEADER_POS[1],
            TIME_HEADER_COLOR,
            "TIME"
        )

        if flighttime_text != self._last_flighttime:
            if self._last_flighttime is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    TIME_READOUT_FONT,
                    right_align(self._last_flighttime),
                    TIME_READOUT_Y,
                    colors.BLACK,
                    self._last_flighttime
                )
            self._last_flighttime = flighttime_text

            _ = graphics.DrawText(
                self.canvas,
                TIME_READOUT_FONT,
                right_align(flighttime_text),
                TIME_READOUT_Y,
                TIME_READOUT_COLOR,
                flighttime_text
            )
            return_flag = True

        if not SHOW_EVEN_MORE_INFO: # if the marquee is enabled, these elements won't be drawn
            if center_row_text != self._last_journey_plus_row:
                if self._last_journey_plus_row is not None:
                    _ = graphics.DrawText(
                        self.canvas,
                        CENTER_READOUT_FONT,
                        CENTER_READOUT_POS[0],
                        CENTER_READOUT_POS[1],
                        colors.BLACK,
                        self._last_journey_plus_row
                    )
                self._last_journey_plus_row = center_row_text

                _ = graphics.DrawText(
                    self.canvas,
                    CENTER_READOUT_FONT,
                    CENTER_READOUT_POS[0],
                    CENTER_READOUT_POS[1],
                    CENTER_READOUT_COLOR,
                    center_row_text
                )
                return_flag = True

        return return_flag

    """ Draw extended aircraft info and journey info as a scrolling marquee """
    @Animator.KeyFrame.add(1) # animation is tied to the frame rate
    def m_marquee(self, count):
        pause_length_sec = 2
        pause_frames = int(pause_length_sec * self.framerate)

        def reinit():
            self._marquee_pos = 1
            self._marquee_init_decrement = pause_frames

        if (
            not self.active_plane_display
            or not SHOW_EVEN_MORE_INFO
            or not (ENHANCED_READOUT or JOURNEY_PLUS)
            or not focus_plane_stats
        ):
            self._last_marquee_str = None
            self._last_marquee_pos = None
            self._last_hexID = None
            reinit()
            return True

        Y_POS = 21
        COLOR = (
            colors.marquee_color_enhanced_readout
            if ENHANCED_READOUT
            else colors.marquee_color_journey_plus
        )
        FONT = fonts.extrasmall
        return_flag = False

        # if the focus plane changes, restart the animation
        if (
            (self._last_hexID is not None
            and focus_plane_stats
            and self._last_hexID != focus_plane_stats.get('ID')
            )
            or self.framerate != self._last_framerate
        ):
            reinit()

        marquee_str_now = active_data.get('AircraftInfo', "NO ADD'L INFO")

        # undraw the last frame
        # note this even works when the string changes
        # (eg: the API returns a result, extending the string length on the next loop)
        if self._last_marquee_pos is not None:
            _ = graphics.DrawText(
                self.canvas,
                FONT,
                self._last_marquee_pos,
                Y_POS,
                colors.BLACK,
                self._last_marquee_str
            )

        self._last_marquee_str = marquee_str_now

        marquee_length = graphics.DrawText(
            self.canvas,
            FONT,
            self._marquee_pos,
            Y_POS,
            COLOR,
            marquee_str_now
        )

        self._last_marquee_pos = self._marquee_pos
        # once we start scrolling, we keep scrolling until the focus plane changes
        if self._marquee_init_decrement <= 0:
            # shift the text left this many pixels per frame (this will apply on the next loop)
            self._marquee_pos -= 1
            self._marquee_init_decrement = 0
        else: # pause the scrolling until the decrement hits 0
            self._marquee_init_decrement -= 1

        # once the whole string has been scrolled through,
        # place the text at the right edge of the screen
        if (self._last_marquee_pos + marquee_length < 0):
            self._marquee_pos = self.canvas.width
            return_flag = True

        if focus_plane_stats:
            self._last_hexID = focus_plane_stats.get('ID')
        else:
            self._last_hexID = None

        return return_flag

    """ Enhanced readout part 1: replace journey with latitude and longitude """
    @Animator.KeyFrame.add(base_refresh_speed)
    def n_lat_lon(self, count):
        if not self.active_plane_display or not ENHANCED_READOUT:
            self._last_latitude = None
            self._last_longitude = None
            return True
        X_POS = 1
        LAT_Y_POS = 12 if not SHOW_EVEN_MORE_INFO else 11
        LON_Y_POS = 18 if not SHOW_EVEN_MORE_INFO else 16
        LATITUDE_COLOR = colors.latitude_color
        LONGITUDE_COLOR = colors.longitude_color
        FONT = fonts.small if not SHOW_EVEN_MORE_INFO else fonts.extrasmall
        return_flag = False

        lat_now = active_data.get('Latitude', "0.000N")
        lon_now = active_data.get('Longitude', "0.000E")

        # Undraw sections
        if self._last_latitude != lat_now:
            if self._last_latitude is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    FONT,
                    X_POS,
                    LAT_Y_POS,
                    colors.BLACK,
                    self._last_latitude
                )
            self._last_latitude = lat_now

            _ = graphics.DrawText(
                self.canvas,
                FONT,
                X_POS,
                LAT_Y_POS,
                LATITUDE_COLOR,
                lat_now
            )
            return_flag = True

        if self._last_longitude != lon_now:
            if self._last_longitude is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    FONT,
                    X_POS,
                    LON_Y_POS,
                    colors.BLACK,
                    self._last_longitude
                )
            self._last_longitude = lon_now

            _ = graphics.DrawText(
                self.canvas,
                FONT,
                X_POS,
                LON_Y_POS,
                LONGITUDE_COLOR,
                lon_now
            )
            return_flag = True

        return return_flag

    """ Static text (altitude, speed, time/rssi/track headers) """
    @Animator.KeyFrame.add(base_refresh_speed)
    def o_active_header(self, count):
        if not self.active_plane_display: return True
        if (
            (JOURNEY_PLUS and not ENHANCED_READOUT)
            or (SHOW_EVEN_MORE_INFO and (JOURNEY_PLUS or ENHANCED_READOUT))
        ):
            HEADER_TEXT_FONT = fonts.microscopic
            micro_font = True
        else:
            HEADER_TEXT_FONT = fonts.small
            micro_font = False
        ALTITUDE_HEADING_COLOR = colors.altitude_heading_color
        SPEED_HEADING_COLOR = colors.speed_heading_color
        TIME_HEADING_COLOR = colors.time_rssi_heading_color
        ACTIVE_TEXT_Y = 25
        _ = graphics.DrawText(
            self.canvas,
            HEADER_TEXT_FONT,
            1,
            ACTIVE_TEXT_Y,
            ALTITUDE_HEADING_COLOR,
            "ALT"
        )
        _ = graphics.DrawText(
            self.canvas,
            HEADER_TEXT_FONT,
            24,
            ACTIVE_TEXT_Y,
            SPEED_HEADING_COLOR,
            "SPD"
        )
        if not JOURNEY_PLUS and not ENHANCED_READOUT:
            _ = graphics.DrawText(
                self.canvas,
                HEADER_TEXT_FONT,
                48,
                ACTIVE_TEXT_Y,
                TIME_HEADING_COLOR,
                "TIME"
            )
        elif not ENHANCED_READOUT and (
            JOURNEY_PLUS and SHOW_EVEN_MORE_INFO
        ):
            _ = graphics.DrawText(
                self.canvas,
                HEADER_TEXT_FONT,
                48 if micro_font else 46,
                ACTIVE_TEXT_Y,
                TIME_HEADING_COLOR,
                "TRCK"
            )
        else:
            _ = graphics.DrawText(
                self.canvas,
                HEADER_TEXT_FONT,
                48 if micro_font else 47,
                ACTIVE_TEXT_Y,
                TIME_HEADING_COLOR,
                "RSSI"
            )

        return True

    """ Altitude change arrow that goes next to the ALT text """
    @Animator.KeyFrame.add(base_refresh_speed)
    def oo_active_header(self, count): # Subaru Oozora?
        if not self.active_plane_display: return True

        HEADER_TEXT_FONT = fonts.microscopic
        ACTIVE_TEXT_Y = 25
        ACTIVE_TEXT_X = 14
        ALTITUDE_HEADING_COLOR = colors.altitude_heading_color
        vertspeed_now: str = active_data.get('VertSpeed')
        if vertspeed_now.startswith('V+'):
            arrow_str = "▲"
        elif vertspeed_now.startswith('V-'):
            arrow_str = "▼"
        else:
            arrow_str = ""

        if self._last_vertspeed_arrow != arrow_str:
            if self._last_vertspeed_arrow is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    HEADER_TEXT_FONT,
                    ACTIVE_TEXT_X,
                    ACTIVE_TEXT_Y,
                    colors.BLACK,
                    self._last_vertspeed_arrow
                )
            self._last_vertspeed_arrow = arrow_str

        _ = graphics.DrawText(
            self.canvas,
            HEADER_TEXT_FONT,
            ACTIVE_TEXT_X,
            ACTIVE_TEXT_Y,
            ALTITUDE_HEADING_COLOR,
            arrow_str
        )

        return True

    """ Our active stats readout. Always includes altitude and speed;
    RSSI and ground track are also handled here, based on what mode is being seen. """
    @Animator.KeyFrame.add(base_refresh_speed)
    def p_active_readout(self, count):
        if not self.active_plane_display:
            self._last_altitude = None
            self._last_speed = None
            self._last_flighttime = None
            # note that self._last_groundspeed is not set here, even
            # though it's being used. `q_enhanced()` (the next method) will do it for us
            return True
        STATS_TEXT_FONT = fonts.smallest_alt if ALTERNATIVE_FONT else fonts.smallest
        ALTITUDE_TEXT_COLOR = colors.altitude_color
        SPEED_TEXT_COLOR = colors.speed_color
        TIME_TEXT_COLOR = colors.time_rssi_color
        READOUT_TEXT_Y = 31
        ALTITUDE_X_POS = 1
        SPEED_X_POS = 24
        # TIME_X_POS controlled by the below function
        return_flag = False

        def right_align(string: str) -> int:
            """ special case to align-right the time output """
            length_s = len(string)
            if length_s <= 4: return 48
            elif length_s == 5: return 44
            elif length_s >= 6: return 40

        altitude_now = active_data.get('Altitude', "0")
        speed_now = active_data.get('Speed', "0")
        flighttime_now = active_data.get('FlightTime', "---")
        rssi_now = active_data.get('RSSI', "0")
        track_now = active_data.get('Track', "T▲0°")

        if self._last_altitude != altitude_now:
            if self._last_altitude is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    STATS_TEXT_FONT,
                    ALTITUDE_X_POS,
                    READOUT_TEXT_Y,
                    colors.BLACK,
                    self._last_altitude
                )
            self._last_altitude = altitude_now

            _ = graphics.DrawText(
                self.canvas,
                STATS_TEXT_FONT,
                ALTITUDE_X_POS,
                READOUT_TEXT_Y,
                ALTITUDE_TEXT_COLOR,
                altitude_now
            )
            return_flag = True

        if self._last_speed != speed_now:
            if self._last_speed is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    STATS_TEXT_FONT,
                    SPEED_X_POS,
                    READOUT_TEXT_Y,
                    colors.BLACK,
                    self._last_speed
                )
            self._last_speed = speed_now

            _ = graphics.DrawText(
                self.canvas,
                STATS_TEXT_FONT,
                SPEED_X_POS,
                READOUT_TEXT_Y,
                SPEED_TEXT_COLOR,
                speed_now
            )
            return_flag = True

        if not JOURNEY_PLUS and not ENHANCED_READOUT:
            if self._last_flighttime != flighttime_now:
                if self._last_flighttime is not None:
                    _ = graphics.DrawText(
                        self.canvas,
                        STATS_TEXT_FONT,
                        right_align(self._last_flighttime),
                        READOUT_TEXT_Y,
                        colors.BLACK,
                        self._last_flighttime
                    )
                self._last_flighttime = flighttime_now

                _ = graphics.DrawText(
                    self.canvas,
                    STATS_TEXT_FONT,
                    right_align(flighttime_now),
                    READOUT_TEXT_Y,
                    TIME_TEXT_COLOR,
                    flighttime_now
                )
                return_flag = True

        elif not ENHANCED_READOUT and (
            JOURNEY_PLUS and SHOW_EVEN_MORE_INFO
        ):
            # when doing this, we remove the leading 'T' in the text and keep the degree symbol
            if self._last_groundtrack != track_now:
                if self._last_groundtrack is not None:
                    _ = graphics.DrawText(
                        self.canvas,
                        STATS_TEXT_FONT,
                        right_align(self._last_groundtrack[1:]),
                        READOUT_TEXT_Y,
                        colors.BLACK,
                        self._last_groundtrack[1:]
                    )
                self._last_groundtrack = track_now

                _ = graphics.DrawText(
                    self.canvas,
                    STATS_TEXT_FONT,
                    right_align(track_now[1:]),
                    READOUT_TEXT_Y,
                    TIME_TEXT_COLOR,
                    track_now[1:]
                )
                return_flag = True

        else: # Enhanced Readout or Journey Plus w/o the marquee
            if self._last_rssi != rssi_now:
                if self._last_rssi is not None:
                    _ = graphics.DrawText(
                        self.canvas,
                        STATS_TEXT_FONT,
                        right_align(self._last_rssi),
                        READOUT_TEXT_Y,
                        colors.BLACK,
                        self._last_rssi
                    )
                self._last_rssi = rssi_now

                _ = graphics.DrawText(
                    self.canvas,
                    STATS_TEXT_FONT,
                    right_align(rssi_now),
                    READOUT_TEXT_Y,
                    TIME_TEXT_COLOR,
                    rssi_now
                )
                return_flag = True

        return return_flag

    """ Enhanced readout part 2: Ground track and Vertical Speed """
    @Animator.KeyFrame.add(base_refresh_speed)
    def q_enhanced(self, count):
        if not self.active_plane_display:
            self._last_groundtrack = None
            self._last_vertspeed = None
            return True
        if not ENHANCED_READOUT:
            self._last_vertspeed = None
            if not (JOURNEY_PLUS and SHOW_EVEN_MORE_INFO):
                # only reset self._last_groundtrack when `p_active_readout()` isn't referencing it
                self._last_groundtrack = None
            return True

        X_POS = 39
        GT_Y_POS = 12
        VS_Y_POS = 18 if not SHOW_EVEN_MORE_INFO else 16
        FONT = fonts.smallest_alt if ALTERNATIVE_FONT else fonts.smallest
        VS_FONT = FONT if not SHOW_EVEN_MORE_INFO else fonts.microscopic
        GT_COLOR = colors.groundtrack_color
        VS_COLOR = colors.verticalspeed_color
        return_flag = False

        groundtrack_now = active_data.get('Track', "T▲0°")
        vertspeed_now = active_data.get('VertSpeed', "V 0")

        # Undraw sections
        if self._last_groundtrack != groundtrack_now:
            if self._last_groundtrack is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    FONT,
                    X_POS,
                    GT_Y_POS,
                    colors.BLACK,
                    self._last_groundtrack
                )
            self._last_groundtrack = groundtrack_now

            _ = graphics.DrawText(
                self.canvas,
                FONT,
                X_POS,
                GT_Y_POS,
                GT_COLOR,
                groundtrack_now
            )
            return_flag = True

        if self._last_vertspeed != vertspeed_now:
            if self._last_vertspeed is not None:
                _ = graphics.DrawText(
                    self.canvas,
                    VS_FONT,
                    X_POS,
                    VS_Y_POS,
                    colors.BLACK,
                    self._last_vertspeed
                )
            self._last_vertspeed = vertspeed_now

            _ = graphics.DrawText(
                self.canvas,
                VS_FONT,
                X_POS,
                VS_Y_POS,
                VS_COLOR,
                vertspeed_now
            )
            return_flag = True

        return return_flag

    """ An indicator of how many planes are in the area """
    @Animator.KeyFrame.add(1) # if the marquee is visible, this draws over it
    def r_plane_count_indicator(self, count):
        if not self.active_plane_display:
            self._last_activeplanes = None
            return True

        def plane_count_indicators(canvas, x_start:int, y_start:int, color, count:int):
            """ draw a stack of pixels to indicate the amount of planes in the area """
            if count > 6: count = 6 # limit to 6
            indicator_color = color
            for i in range(count):
                canvas.SetPixel(
                    x_start,
                    y_start - (i * 2),
                    indicator_color.red,
                    indicator_color.green,
                    indicator_color.blue
                )

        INDICATORS_X = 63
        INDICATORS_Y = 17
        plane_count_now = len(relevant_planes)

        if self._last_activeplanes != plane_count_now:
            if self._last_activeplanes is not None:
                plane_count_indicators(
                    self.canvas,
                    INDICATORS_X,
                    INDICATORS_Y,
                    colors.BLACK,
                    self._last_activeplanes
                    )
            self._last_activeplanes = plane_count_now
        plane_count_indicators(
            self.canvas,
            INDICATORS_X,
            INDICATORS_Y,
            colors.plane_count_color,
            plane_count_now
            )
        return True

    """ Switch-time progress bar at the bottom """
    @Animator.KeyFrame.add(base_refresh_speed)
    def s_switch_progress(self, count):
        if not DISPLAY_SWITCH_PROGRESS_BAR or not self.active_plane_display:
            self._last_switch_progress_bar = None
            self._focus_plane_next_switch = 0
            self._focus_plane_switch_delta = 0
            return True

        plane_count_now = len(relevant_planes)
        BASELINE_Y = 31
        X_START = 0

        # get our relative time to live
        # note that with the new selection algorithm, the delta for determining how long
        # of a bar to draw isn't fixed unlike the previous algorithm, so every time
        # the next selection time is bumped up, we store it for the bar length calculation
        next_select = focus_plane_iter + (focus_plane_TTL - focus_plane_infocus)
        if next_select > self._focus_plane_next_switch:
            self._focus_plane_next_switch = next_select
            self._focus_plane_switch_delta = next_select - focus_plane_iter

        if plane_count_now < 2 or selection_override:
            fill_length = 0
        else:
            if (
                focus_plane_TTL <= 0
                or next_select == 0
                or self._focus_plane_switch_delta == 0
            ):
                fill_length = 0
            else:
                # this moves the progress bar leftward as the next select iteration approaches
                fill_length = int(
                    round(
                        ((focus_plane_TTL - focus_plane_infocus)
                         / self._focus_plane_switch_delta) * self.matrix.width, 0)
                )

        def draw_line(canvas, x_start:int, y_start:int, color, count:int):
            """ draw a horizontal line of given pixel length (this is not graphics.DrawLine) """
            if count is None:
                count = 0
            if count > self.matrix.width:
                count = self.matrix.width
            indicator_color = color
            for i in range(count):
                canvas.SetPixel(
                    x_start + i,
                    y_start,
                    indicator_color.red,
                    indicator_color.green,
                    indicator_color.blue
                )

        if self._last_switch_progress_bar != fill_length:
            if self._last_activeplanes is not None:
                draw_line(
                    self.canvas,
                    X_START,
                    BASELINE_Y,
                    colors.BLACK,
                    self._last_switch_progress_bar
                    )
            self._last_switch_progress_bar = fill_length

            draw_line(
                self.canvas,
                X_START,
                BASELINE_Y,
                colors.switch_progress_color,
                fill_length
                )
            return True
        return False

    # ========== Property Controls ===========
    # ========================================
    """ Control the screen brightness """
    @Animator.KeyFrame.add(1)
    def aaa_brightness_switcher(self, count):
        self._last_brightness = self.matrix.brightness
        ignore_active_brightness = False
        if DISABLE_ACTIVE_BRIGHTNESS_AT_NIGHT and is_night:
            ignore_active_brightness = True
        if (
            active_plane_display
            and ACTIVE_PLANE_DISPLAY_BRIGHTNESS is not None
            and not ignore_active_brightness
        ):
            self.matrix.brightness = ACTIVE_PLANE_DISPLAY_BRIGHTNESS
        else:
            try:
                self.matrix.brightness = current_brightness # read the global commanded brightness
            except Exception:
                self.matrix.brightness = BRIGHTNESS
        if self._last_brightness != self.matrix.brightness:
            # force a redraw of all changing elements as only static elements directly inherit the brightness change
            # recall that if these variables are None, each respective function will attempt to redraw the element
            self.reinit()

    """ Actually show the display """
    @Animator.KeyFrame.add(1)
    def z_sync(self, count):
        # Redraw screen every frame (do not set equal to self.canvas)
        _ = self.matrix.SwapOnVSync(self.canvas)

    def run_screen(self):
        global DISPLAY_IS_VALID
        while not self.exit_signal.is_set():
            try:
                # Start loop
                self.play()

            except (KeyboardInterrupt, ImportError):
                return

            except AttributeError as e:
                self.itbroke_count += 1
                self.a_clear_screen()
                msg = str(e)
                main_logger.error("*************************************************")
                main_logger.error("*    The colors.py file is missing an entry.    *")
                main_logger.error(f"{msg}")
                main_logger.error("*                                               *")
                main_logger.error("*       The display will not longer run.        *")
                main_logger.error("*************************************************")
                write_bad_state_semaphore(True)
                time.sleep(2) # let `display_FPS_counter` poll the state before this exits
                DISPLAY_IS_VALID = False
                return

            except Exception as e:
                self.itbroke_count += 1
                if self.itbroke_count > 5:
                    self.a_clear_screen()
                    main_logger.error("*************************************************")
                    main_logger.error("*   Display thread has failed too many times.   *")
                    main_logger.error("*        Display will no longer be seen!        *")
                    main_logger.error("*  Please raise this issue with the developer.  *")
                    main_logger.error("*************************************************")
                    write_bad_state_semaphore(True)
                    time.sleep(2)
                    DISPLAY_IS_VALID = False
                    return
                main_logger.exception(f"Display thread error ({e}), count {self.itbroke_count}:\n")
                time.sleep(5)
                self.a_clear_screen()
                time.sleep(5)
                continue # restart

        self.a_clear_screen()
        self.reset_scene()
        main_logger.debug("Display exited.")

# =========== Initialization II ============
# ==========================================

timekeeper = threading.Thread(target=timesentinel, name='Clock-Tower', daemon=True)
timekeeper.start()

main_logger.info("Checking for running instances of FlightGazer before continuing...")
try:
    matching_processes = match_commandline(Path(__file__).name, 'python')
except KeyboardInterrupt:
    main_logger.critical("Exit commanded before full initialization could complete.")
    sys.exit(1)
# when we scan for all processes, it will include this process as well (note: when using a debugger, raise this to 2)
if len(matching_processes) > 1:
    main_logger.critical("FlightGazer is already running! Only one instance can be running!")
    main_logger.warning("Matching processes:")
    for elem in matching_processes:
        process_ID = elem['pid']
        process_name = elem['name']
        process_started = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(elem['create_time']))
        if process_ID != this_process.pid:
            main_logger.warning(f"   PID {process_ID} -- [ {process_name} ] started: {process_started}")
    main_logger.critical(f"This current instance (PID {this_process.pid}) of FlightGazer will now exit.")
    time.sleep(1)
    sys.exit(1)
else:
    del matching_processes
    main_logger.info("Preflight check complete.")

procmon = threading.Thread(target=perf_monitoring, name='Resource-Monitor', daemon=True)
procmon.start()
json_writer = threading.Thread(target=WriteState, name='JSON-Writer', daemon=True)
if WRITE_STATE:
    json_writer.start() # recall, the state file isn't written until the main loop starts, this just initializes it
configuration_check() # very important

# start all the display-related threads before the API check and dump1090 load-in
if DISPLAY_IS_VALID and not NODISPLAY_MODE:
    main_logger.info("Initializing display...")
    if 'RGBMatrixEmulator' in sys.modules:
        main_logger.info("We are using 'RGBMatrixEmulator'")
        main_logger.warning("Running the emulator is slow! Animations may be laggy.")
    else:
        main_logger.info("We are using 'rgbmatrix'")
    if ENHANCED_READOUT_AS_FALLBACK and API_KEY:
        enhanced_readout_wait_condition = threading.Condition()
        """ Create a way to synchronize the API caller and Display Feeder when the Display Feeder switches
        the display output type. Only exists when `ENHANCED_READOUT_AS_FALLBACK` and `API_KEY` are enabled.
        Note that this is still safe to use even if the API_KEY is disabled later on as the API caller will
        simply return before waiting for this Condition. """
    if not EMULATE_DISPLAY and is_posix and os.geteuid() != 0:
        main_logger.critical("*************************************************")
        main_logger.critical("*   Display driver 'rgbmatrix' requires root!   *")
        main_logger.critical("*      Please run FlightGazer using sudo.       *")
        main_logger.critical("*************************************************")
        write_bad_state_semaphore(True)
        main_logger.critical("FlightGazer has exited.")
        sys.exit(1)
    try:
        display = Display(EXIT_EVENT)
        display_stuff = threading.Thread(target=display.run_screen, name='Display-Driver', daemon=True)
        display_fps_thread = threading.Thread(target=display_FPS_counter, name='FPS-Counter', args=(display,), daemon=True)
        brightness_stuff = threading.Thread(target=brightness_controller, name='Brightness-Controller', daemon=True)
        display_sender = threading.Thread(target=DisplayFeeder, name='Display-Feeder', daemon=True)
        center_row_control = threading.Thread(target=clock_center_cycler, name='Clock-Center-Cycler', daemon=True)
        display_stuff.start()
        display_fps_thread.start()
        brightness_stuff.start()
        display_sender.start()
    except OSError:
        DISPLAY_IS_VALID = False
        main_logger.exception("RGBMatrixEmulator failed to start. No display will be available!")
        time.sleep(5)
    except Exception as e:
        DISPLAY_IS_VALID = False
        main_logger.exception(f"Display failed to start: {e}.")
        time.sleep(5)
if not DISPLAY_IS_VALID and not NODISPLAY_MODE:
    write_bad_state_semaphore(True)

# do this after display init
signal.signal(signal.SIGINT, preinit_handler)
signal.signal(signal.SIGTERM, preinit_handler)

get_ip()
HOSTNAME = socket.gethostname()
main_logger.info(f"Running from {CURRENT_IP} ({HOSTNAME})")
if not CURRENT_IP:
    main_logger.warning("Could not determine the current IP address at startup! "
                        "Some functionality may be limited or unavailable.")
    main_logger.info(">>> If this device is normally connected to a network, "
                     "it is recommended to restart FlightGazer to restore functionality.")
    write_bad_state_semaphore(True)

flyby_stats() # initialize the stats writer

api_scheduling_thread = threading.Thread(target=API_Scheduler, name='API-Scheduler', daemon=True)
# the API init check must be run after display init; runs in the background while we do other things
threading.Thread(target=configuration_check_api, name='API-init', daemon=True).start()

# define our scheduled tasks (our "one-shot" functions)
# NB: order matters in how these are registered as these run sequentially when asked to run at the same time
main_scheduler.every().day.at("00:00").do(suntimes) # do this first since `runtime_accumulators_reset()` takes a few seconds
main_scheduler.every().day.at("00:00").do(runtime_accumulators_reset)
main_scheduler.every().hour.at(":00").do(flyby_stats)
main_scheduler.every().day.at("23:59:58").do(flyby_stats) # get us the day's total count before reset
main_scheduler.every().hour.do(get_ip) # in case the IP changes

try:
    if PREFER_LOCAL and not is_posix:
        main_logger.info("PREFER_LOCAL is enabled but this is not a posix system. Falling back to using the network.")
    if NO_DUMP978_SEARCH:
        main_logger.info("Searching for dump1090...")
        dump1090_check()
    else:
        main_logger.info("Beginning search for both dump1090 and dump978...")
        with CF.ThreadPoolExecutor(
            max_workers=2,
            thread_name_prefix="search-thread"
            ) as search_thread_executor:
            search_futures = [
                search_thread_executor.submit(dump1090_check),
                search_thread_executor.submit(dump978_check)
                ]
            try:
                while search_futures:
                    done, pending = CF.wait(
                        search_futures,
                        timeout=0.1,
                        return_when=CF.FIRST_COMPLETED
                    )
                    if EXIT_EVENT.is_set():
                        main_logger.debug("Canceling search")
                        for fut in pending:
                            fut.cancel()
                        search_thread_executor.shutdown(wait=False, cancel_futures=True)
                        raise KeyboardInterrupt
                    search_futures = list(pending)
            except KeyboardInterrupt:
                EXIT_EVENT.set()
                raise
except KeyboardInterrupt:
    time.sleep(0.1)
    main_logger.critical("Exit commanded before full initialization could complete.")
    sys.exit(1)

if DUMP1090_JSON and DUMP978_JSON:
    main_logger.info("Both dump1090 and dump978 are available, setting up speed tweaks...")
    data_threadpool = CF.ThreadPoolExecutor(max_workers=2, thread_name_prefix="data-fetcher-worker")
    USING_THREADPOOL = True
    main_logger.info("Tweaks applied.")

if DUMP1090_JSON is None and not DISPLAY_IS_VALID:
    main_logger.critical("Unable to successfully connect to dump1090 and no display is available.")
    main_logger.critical("FlightGazer will now exit.")
    write_bad_state_semaphore(True)
    time.sleep(3)
    sys.exit(1)

read_1090_config()
main_scheduler.every(10).minutes.do(read_1090_config, initialize=False) # check for position changes and receiver updates
suntimes()

if DATABASE_FILE.exists():
    main_logger.info("Aircraft database is present.")
    try:
        from utilities.database_lookup import DatabaseHandler
        db = DatabaseHandler(database_location=DATABASE_FILE, timeout=LOOP_INTERVAL)
        DATABASE_CONNECTED = db.connect()
        if db.is_connected():
            main_logger.info(f"Successfully connected to \'{DATABASE_FILE}\'")
            database_ver = db.database_version
            main_scheduler.every().hour.do(aircraft_db_checker)
        else:
            main_logger.error("Could not connect to the database.")
    except ImportError:
        main_logger.warning("Failed to load required database handler. "
                            "Some additional aircraft info may not be available.")
else:
    main_logger.warning("Aircraft database is unavailable as it could not be found.")

# the below must be done after reading the location
# we don't bother trying to set this up in another background thread since
# this takes less than a second and we already did the setup for all the other stuff
if OPENWEATHER_API_KEY and DISPLAY_IS_VALID:
    if LOCATION_IS_SET:
        if CLOCK_CENTER_ENABLED and (
            any(v in (4, 5) for v in CLOCK_CENTER_ROW.values())
            or CLOCK_CENTER_ROW_CYCLE
        ):
            main_logger.info("OpenWeather API key provided, checking its validity...")
            WX_stuff = wx_API()
            if WX_stuff.get_weather():
                main_logger.info(f"API key \'***{OPENWEATHER_API_KEY[-5:]}\' is valid and weather data successfully received.")
                match UNITS_WX:
                    case 1:
                        main_logger.info("Using metric weather units.")
                    case 2:
                        main_logger.info("Using U.S. customary weather units.")
                    case _:
                        main_logger.info("Using aeronautical weather units.")

                # recall that since the scheduler handles jobs in the order they're registered
                # this will be the last job executed at the top of each hour
                main_scheduler.every().hour.at(":00").do(WX_stuff.get_weather)
                main_scheduler.every().hour.at(":15").do(WX_stuff.get_weather)
                main_scheduler.every().hour.at(":30").do(WX_stuff.get_weather)
                main_scheduler.every().hour.at(":45").do(WX_stuff.get_weather)
            else:
                main_logger.warning("Call to OpenWeather API failed. Weather information will be unavailable.")
        else:
            main_logger.warning(
                "OpenWeather API key is present, "
                "but the option to show weather information "
                "on the clock is not set. Not using the weather API."
            )
    else:
        main_logger.warning(
            "OpenWeather API key is present but location is not set. "
            "Weather information will be unavailable."
        )

api_init_wait_event.wait(timeout=10)

def main() -> None:
    """ Enters the main loop. """
    # define our main threads
    periodic_stuff = threading.Thread(target=schedule_thread, name='Scheduling-Thread', daemon=True)
    periodic_stuff.start()
    main_stuff = threading.Thread(target=main_loop_generator, name='Main-Data-Loop', daemon=True)
    airplane_watcher = threading.Thread(target=AirplaneParser, name='Airplane-Parser', daemon=True)
    api_getter = threading.Thread(target=APIFetcher, name='API-Fetch-Thread', daemon=True)
    receiver_stuff = threading.Thread(target=read_receiver_stats, name='Receiver-Poller', daemon=True)
    watchdog_stuff = threading.Thread(target=dump1090Watchdog, name='Dump1090-Watchdog', daemon=True)
    console_stuff = threading.Thread(target=PrintToConsole, name='Console-Printer', daemon=True)
    syncing_stuff = threading.Thread(target=synchronizer, name='Synchronization-Thread', daemon=True)
    dxing_stuff = threading.Thread(target=DistantDeterminator, name='Distance-Watcher', daemon=True)
    # DXing -> https://en.wikipedia.org/wiki/DXing
    watchdogging = threading.Thread(target=systemd_watchdog, name='Watchdogger', daemon=True)
    main_logger.info("Cleared for takeoff.")
    systemd_notify('READY=1')
    systemd_notify('STATUS=Normal operation.')
    if SYSTEMD_WATCHDOG_SEC:
        watchdogging.start()

    if INTERACTIVE and not INSIDE_TMUX:
        try:
            print("\nInteractive mode enabled. Pausing here for 15 seconds\n"
                "so you can read the above output before we enter the main loop.")
            print("If you need to review the output again, review the log file at:\n"
                f"     \'{LOGFILE}\'")
            print("Or, you can press the \'Pause/Break\' key at any time to pause the output.\n")
            interactive_wait_time = 15
            # silly random distractions while you wait
            if random.randint(0,1) == 1 and (DISPLAY_IS_VALID and not EMULATE_DISPLAY):
                interactive_wait_time -= 5
                time.sleep(5)
                print("\x1b[3mProtip\x1b[0m: If you're not using a physical RBG-Matrix display,\n"
                    "        use RGBMatrixEmulator to see the display on a webpage instead!")
            if random.randint(0,1) == 1:
                interactive_wait_time -= 5
                time.sleep(5)
                if random.randint(0,1) == 1:
                    print("\n\x1b[3mDid you know?\x1b[0m The color gradient in the FlightGazer logo comes from the\n"
                        "              color scale used on the dump1090 map that corresponds to plane altitude.")
                else:
                    print("\nCheck the FlightGazer logo closely. Notice something?")
            if random.randint(0,1) == 1:
                interactive_wait_time -= 5
                time.sleep(5)
                print("\nIf you are reading this, WeegeeNumbuh1 says: \"\x1b[3mHi. Thanks for using this program!\x1b[0m\"")

            time.sleep(interactive_wait_time)
            del interactive_wait_time
        except KeyboardInterrupt:
            time.sleep(0.1)
            main_logger.critical("FlightGazer start aborted.")
            sys.exit(1)

    if not INTERACTIVE and FORGOT_TO_SET_INTERACTIVE:
        print("\nNotice: It seems that this script was run directly instead of through the initalization script.\n"
              "Normally, outputs shown here are not usually seen and are written to the log.\n"
              "\x1b[0;30;43mIf you want to see data, use Ctrl+C to quit and pass the interactive flag (-i) instead.\x1b[0m\n"
              "If you close this window now, FlightGazer will exit uncleanly.\a\n")

    # register our loop breaker after the above setup
    signal.signal(signal.SIGTERM, sigterm_handler)
    signal.signal(signal.SIGINT, sigterm_handler)
    if is_posix:
        if INSIDE_TMUX:
            signal.signal(signal.SIGHUP, abnormal_handler)
        else:
            signal.signal(signal.SIGHUP, sigterm_handler)

    global dump1090
    dump1090 = "readsb" if is_readsb else "dump1090" # tweak our text output where necessary
    main_logger.debug("Firing up threads...")
    main_stuff.start()
    syncing_stuff.start()
    airplane_watcher.start()
    api_getter.start()
    receiver_stuff.start()
    watchdog_stuff.start()
    console_stuff.start()
    dxing_stuff.start()
    if CLOCK_CENTER_ROW_CYCLE:
        center_row_control.start()
    main_logger.debug(f"Running with {this_process.num_threads()} threads, with CPU priority {this_process.nice()}")
    print()
    main_logger.info("========== Main loop started! ===========")
    main_logger.info("=========================================")
    if INTERACTIVE:
        main_logger.removeHandler(main_logger.handlers[0]) # remove the logger stdout stream
    if is_posix:
        faultdump_handle = open(FAULTDUMP, 'w')
        faulthandler.enable(faultdump_handle, all_threads=True)
    if DUMP1090_JSON is None:
        systemd_notify('STATUS=DEGRADED: No dump1090 connection.')
        main_logger.error("There is no connection to dump1090! FlightGazer may not be useful in its current state.")
        main_logger.info(">>> Please check your settings, network connection, "
                         "and/or the status of dump1090. Then, restart FlightGazer.")

    while True: #keep-alive
        time.sleep(1)
        if not main_stuff.is_alive(): # bad, we need to leave
            main_logger.critical("Main processing thread has crashed! Cannot continue.")
            abnormal_handler(signal.SIGABRT,"")

# finally
if __name__ == '__main__': main()