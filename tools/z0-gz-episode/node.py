"""The playout node, seen from x: copy files to it, run a tool on it.

x has no ffmpeg and the node has no view of the share, so clips go into a
folder that both can see and the tool runs inside the container.
"""
import json
import os
import shutil
import subprocess

NODE = "132"
MEDIA_ON_X = "/z1-pool/channelz0/media"
MEDIA = "/mnt/main-data/channelz0"          # the same folder inside the node
STAGE_DIR = ".z0-episodes"
TOOLS = MEDIA + "/.z0tools/tools/z0-gz-episode"
CT_ROOT = 100000            # root inside the unprivileged container
EXIT_CLIP = 3               # the tools' own: the file is at fault, not the node

# The node is on air.  Its encoder is in another cgroup, so nice alone would
# not hold this back from it.
LIMITS = ("CPUWeight=5", "CPUQuota=300%", "Nice=19", "RuntimeMaxSec=7200")


class NodeError(Exception):
    """The node is at fault, so the same files are worth trying again."""


class BadInput(Exception):
    """A file is at fault.  The message names it."""


def _on_x(name):
    return os.path.join(MEDIA_ON_X, STAGE_DIR, name)


def there(name):
    return "%s/%s/%s" % (MEDIA, STAGE_DIR, name)


def workdir(name):
    """A folder that stays, for a tool to keep files in.  Made from here: the
    node may not create anything beside it."""
    os.makedirs(_on_x(name), exist_ok=True)
    os.chown(_on_x(name), CT_ROOT, CT_ROOT)
    return there(name)


def stage(name, clips, names_only=()):
    """Copy `clips` ({relative path: source}) to where the node sees them.
    `names_only` files arrive empty: only their names are reported."""
    base = _on_x(name)
    shutil.rmtree(base, ignore_errors=True)
    for rel in [*clips, *names_only]:
        dst = os.path.join(base, "clips", rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if rel not in clips:
            open(dst, "wb").close()
            continue
        # cp clones the blocks inside one pool, so a big clip costs nothing.
        subprocess.run(["cp", "--reflink=auto", "--", clips[rel], dst], check=True)
        os.chmod(dst, 0o644)
    os.chown(base, CT_ROOT, CT_ROOT)
    return base


def clear(name):
    shutil.rmtree(_on_x(name), ignore_errors=True)


def run(tool, *args):
    """Run one of the tools and return the JSON it prints."""
    limits = [arg for limit in LIMITS for arg in ("-p", limit)]
    done = subprocess.run(
        ["pct", "exec", NODE, "--", "systemd-run", "--quiet", "--wait", "--pipe",
         "--collect", *limits, "python3", "%s/%s" % (TOOLS, tool), *args],
        capture_output=True, text=True, stdin=subprocess.DEVNULL)

    last = (done.stderr.strip().splitlines() or ["no message"])[-1]
    if done.returncode == EXIT_CLIP:
        raise BadInput(last)
    if done.returncode != 0:
        raise NodeError("exit %d: %s" % (done.returncode, last))
    return json.loads(done.stdout)
