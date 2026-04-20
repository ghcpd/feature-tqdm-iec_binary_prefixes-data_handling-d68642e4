"""Usage:
  7zx.py [--help | options] <zipfiles>...

Options:
  -h, --help     Print this help and exit
  -v, --version  Print version and exit
  -c, --compressed       Use compressed (instead of uncompressed) file sizes
  -s, --silent   Do not print one row per zip file
  -y, --yes      Assume yes to all queries (for extraction)
  -S, --summary  Print post-extraction summary with compression statistics
  -D=<level>, --debug=<level>
                 Print various types of debugging information. Choices:
                         CRITICAL|FATAL
                         ERROR
                         WARN(ING)
                         [default: INFO]
                         DEBUG
                         NOTSET
  -d, --debug-trace      Print lots of debugging information (-D NOTSET)
"""
import logging
import os
import pty
import re
import subprocess  # nosec
import time

from argopt import argopt

from tqdm import tqdm
from tqdm.utils import compression_ratio_fmt

__author__ = "Casper da Costa-Luis <casper.dcl@physics.org>"
__licence__ = "MPLv2.0"
__version__ = "0.2.2"
__license__ = __licence__

RE_SCN = re.compile(r"([0-9]+)\s+([0-9]+)\s+(.*)$", flags=re.M)


def main():
    args = argopt(__doc__, version=__version__).parse_args()
    if args.debug_trace:
        args.debug = "NOTSET"
    logging.basicConfig(level=getattr(logging, args.debug, logging.INFO),
                        format='%(levelname)s:%(message)s')
    log = logging.getLogger(__name__)
    log.debug(args)

    # Get compressed sizes
    zips = {}
    # Track both compressed and uncompressed sizes for summary
    archive_stats = {}
    for fn in args.zipfiles:
        info = subprocess.check_output(["7z", "l", fn]).strip()  # nosec
        finfo = RE_SCN.findall(info)  # size|compressed|name

        # builtin test: last line should be total sizes
        log.debug(finfo)
        totals = list(map(int, finfo[-1][:2]))
        # log.debug(totals)
        for s in range(2):  # size|compressed totals
            totals_s = sum(map(int, (inf[s] for inf in finfo[:-1])))
            if totals_s != totals[s]:
                log.warn("%s: individual total %d != 7z total %d",
                         fn, totals_s, totals[s])
        fcomp = {n: int(c if args.compressed else u) for (u, c, n) in finfo[:-1]}
        # log.debug(fcomp)
        # zips  : {'zipname' : {'filename' : int(size)}}
        zips[fn] = fcomp
        archive_stats[fn] = {
            'uncompressed': totals[0],
            'compressed': totals[1],
            'file_count': len(finfo) - 1,
        }

    # Extract
    cmd7zx = ["7z", "x", "-bd"]
    if args.yes:
        cmd7zx += ["-y"]
    log.info("Extracting from %d file(s)", len(zips))
    extract_times = {}
    with tqdm(total=sum(sum(fcomp.values()) for fcomp in zips.values()),
              unit="B", unit_scale=True, unit_divisor=1024) as tall:
        for fn, fcomp in zips.items():
            archive_start = time.monotonic()
            md, sd = pty.openpty()
            ex = subprocess.Popen(  # nosec
                cmd7zx + [fn],
                bufsize=1,
                stdout=md,  # subprocess.PIPE,
                stderr=subprocess.STDOUT)
            os.close(sd)
            with open(md, buffering=1) as m:
                with tqdm(total=sum(fcomp.values()), disable=len(zips) < 2,
                          leave=False, unit="B", unit_scale=True,
                          unit_divisor=1024) as t:
                    if not hasattr(t, "start_t"):  # disabled
                        t.start_t = tall._time()
                    while True:
                        try:
                            l_raw = m.readline()
                        except OSError:
                            break
                        ln = l_raw.strip()
                        if ln.startswith("Extracting"):
                            exname = ln[len("Extracting"):].lstrip()
                            s = fcomp.get(exname, 0)  # 0 is likely folders
                            t.update(s)
                            tall.update(s)
                        elif ln:
                            if not any(
                                    ln.startswith(i)
                                    for i in ("7-Zip ", "p7zip Version ",
                                              "Everything is Ok", "Folders: ",
                                              "Files: ", "Size: ", "Compressed: ")):
                                if ln.startswith("Processing archive: "):
                                    if not args.silent:
                                        elapsed = t.start_t - tall.start_t
                                        archive_name = ln.replace(
                                            "Processing archive: ", "")
                                        size_str = tqdm.format_sizeof(
                                            sum(fcomp.values()))
                                        t.write(t.format_interval(elapsed) +
                                                f' {archive_name} ({size_str}B)')
                                else:
                                    t.write(ln)
            ex.wait()
            extract_times[fn] = time.monotonic() - archive_start

    # Print summary if requested
    if getattr(args, 'summary', False) and archive_stats:
        print("\n--- Extraction Summary ---")
        total_uncompressed = 0
        total_compressed = 0
        total_files = 0
        for fn, stats in archive_stats.items():
            ratio_str = compression_ratio_fmt(
                stats['uncompressed'], stats['compressed'])
            elapsed = extract_times.get(fn, 0)
            elapsed_str = tqdm.format_interval(elapsed)
            size_str = tqdm.format_sizeof(stats['uncompressed'],
                                          suffix='B', divisor=1024)
            print(f"  {os.path.basename(fn)}: {stats['file_count']} files, "
                  f"{size_str}, ratio {ratio_str}, time {elapsed_str}")
            total_uncompressed += stats['uncompressed']
            total_compressed += stats['compressed']
            total_files += stats['file_count']
        if len(archive_stats) > 1:
            total_ratio = compression_ratio_fmt(
                total_uncompressed, total_compressed)
            total_size = tqdm.format_sizeof(total_uncompressed,
                                            suffix='B', divisor=1024)
            print(f"  Total: {total_files} files, {total_size}, "
                  f"ratio {total_ratio}")


main.__doc__ = __doc__

if __name__ == "__main__":
    main()
