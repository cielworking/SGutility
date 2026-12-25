"""Publish one generated commit from an Actions checkout without replacing newer work."""

import os
import subprocess
import time


def git(*args, check=True):
    return subprocess.run(
        ["git", *args], text=True, stdout=subprocess.PIPE, check=check,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_EDITOR": "true"},
    )


def revision(ref):
    return git("rev-parse", ref).stdout.strip()


def ancestor(old, new):
    return git("merge-base", "--is-ancestor", old, new, check=False).returncode == 0


def feeds_changed(old, new):
    return set(git("diff", "--name-only", old, new, "--", "data/").stdout.splitlines())


def fetch_main():
    git("fetch", "--no-tags", "origin", "refs/heads/main")
    return revision("FETCH_HEAD")


def push_main():
    return git("push", "--porcelain", "origin", "HEAD:refs/heads/main", check=False)


def publish():
    # git-auto-commit-action made exactly one local commit and did not push.
    base = revision("HEAD^")
    for attempt in range(1, 5):
        latest = fetch_main()
        if ancestor("HEAD", latest):
            print("The generated commit was already published.")
            return
        if latest != base:
            if not ancestor(base, latest):
                raise RuntimeError("Unexpected main history. Refusing to overwrite it.")
            # A JSON snapshot must not become a line-by-line mix of two runs.
            overlap = feeds_changed(base, latest) & feeds_changed(base, "HEAD") & feeds_changed(latest, "HEAD")
            if overlap:
                raise RuntimeError(f"Newer upstream data needs reconciliation: {sorted(overlap)}")
            # Renderers also touch files outside each job's file_pattern. Keep
            # those local only. A genuine content conflict must stop publication.
            git("-c", "user.name=github-actions[bot]",
                "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                "rebase", "--autostash", latest)
            base = latest
            if revision("HEAD") == latest:
                print("The same changes are already on main.")
                return

        pushed = push_main()
        print(pushed.stdout, end="")
        if not pushed.returncode:
            return
        # Includes remote 'cannot lock ref ... is at X but expected Y'.
        # Check the actual branch tip, independent of Git's error wording.
        tip = fetch_main()
        if ancestor("HEAD", tip):
            return
        if tip == latest or not ancestor(latest, tip) or attempt == 4:
            pushed.check_returncode()
        print(f"main advanced during push. Retrying against {tip[:12]} (attempt {attempt + 1}/4).")
        time.sleep(attempt * 2)


if __name__ == "__main__":
    publish()
