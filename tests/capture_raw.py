"""R54: capture a certification-log producer's output as RAW BYTES at the first
boundary — no decoding, no re-encoding, no replacement.

    python tests/capture_raw.py --log <file> -- <command> [args...]

Runs ``command`` with stdout and stderr merged into ONE pipe, writes every byte it
emits to ``<file>`` unchanged (and echoes the same bytes to this process's stdout so
the CI console still shows the run), and exits with the command's own exit code.

Why: the Windows workflow captured Blender with ``& blender … 2>&1 | Tee-Object``.
PowerShell DECODES native output (with UTF8Encoding($false), whose decoder REPLACES
invalid bytes with U+FFFD instead of failing) and Tee-Object RE-ENCODES it. The gate's
strict UTF-8 read (R53-1) then validated PowerShell's re-encoding, not the bytes the
producer wrote: an invalid byte in an otherwise honest log was laundered into a valid
U+FFFD and certified. Capturing raw bytes here makes the file the gate reads
byte-identical to what the producer wrote, so R53-1's strict decode now judges the
original output.

Exit status: the command's exit code (a negative POSIX signal status -N maps to
128+N). If the command cannot be started, or the log cannot be written, this exits
nonzero, so the gate's --exit-code check fails closed."""
import subprocess
import sys

_CHUNK = 65536


def _usage(msg):
    sys.stderr.write("capture_raw: %s\nusage: capture_raw.py --log FILE -- CMD [ARGS...]\n"
                     % msg)
    return 2


def main(argv):
    if len(argv) < 4 or argv[0] != "--log" or argv[2] != "--":
        return _usage("bad arguments %r" % (argv,))
    log_path, cmd = argv[1], argv[3:]
    out = getattr(sys.stdout, "buffer", None)
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        while True:
            chunk = proc.stdout.read1(_CHUNK) if hasattr(proc.stdout, "read1") \
                else proc.stdout.read(_CHUNK)
            if not chunk:
                break
            log.write(chunk)
            if out is not None:
                out.write(chunk)
                out.flush()
        proc.stdout.close()
        rc = proc.wait()
    return rc if rc >= 0 else 128 - rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
