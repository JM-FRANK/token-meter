"""Add or remove a quiet usage tap in an existing Bash status line."""
import argparse
import os
from pathlib import Path
import shlex
import stat
import tempfile
import subprocess

from i18n import say

BASE = Path(__file__).resolve().parent
ANCHOR = 'input=$(cat)\n'
START = '# Token Meter: begin\n'
END = '# Token Meter: end\n'


def patch(script, helper, remove=False):
    program = shlex.quote(str(helper))
    hook = (START +
            f"""if [[ "$input" == *'"rate_limits"'* && -x {program} ]]; then
  printf '%s' "$input" | {program} >/dev/null 2>&1 || :
fi
""" + END)
    if remove:
        if hook not in script:
            raise ValueError(say('No matching Token Meter step found. Your script was not changed.', '找不到匹配的采集步骤，保留现有脚本'))
        return script.replace(hook, '', 1)
    if hook in script:
        return script
    if (START in script or END in script or script.count(ANCHOR) != 1
            or not script.startswith('#!/usr/bin/env bash\n')):
        raise ValueError(say('This status line has an unsupported layout. Your script was not changed.', '状态栏结构已变化，保留现有脚本'))
    return script.replace(ANCHOR, ANCHOR + hook, 1)


def install(path, helper, remove=False):
    if path.is_symlink() or not path.is_file():
        raise ValueError(say('Expected a regular file', '需要常规文件'))
    if not remove and not os.access(helper, os.X_OK):
        raise ValueError(say('claude-sample is missing or not executable', '找不到可执行的 claude-sample'))
    old = path.read_bytes()
    new = patch(old.decode(), helper, remove).encode()
    if new == old:
        return
    subprocess.run(['/bin/bash', '-n'], input=new, check=True)
    backup = path.with_suffix('.sh.before-token-meter')
    if not remove and not backup.exists():
        with backup.open('xb') as out:
            out.write(old)
    mode = stat.S_IMODE(path.stat().st_mode)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        out.write(new)
    try:
        tmp.chmod(mode)
        if path.read_bytes() != old:
            raise ValueError(say('Another program changed the status line. Your script was not changed.', '状态栏已被其他程序修改，保留现有脚本'))
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--remove', action='store_true')
    parser.add_argument('--script', type=Path, default=Path.home()/'.claude/statusline.sh',
                        help=say('path to your existing Bash status line script', '已有的 Bash 状态栏脚本路径'))
    args = parser.parse_args()
    try:
        install(args.script, BASE/'claude-sample', args.remove)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
