import json
import os
from pathlib import Path
import socket
import socketserver
import struct
import subprocess
import tempfile
import textwrap
import threading
import unittest


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / ".github" / "scripts"


class BuildScriptsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / ".github").mkdir()
        (self.root / ".github" / "scripts").symlink_to(SCRIPTS, target_is_directory=True)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for version in ("8.1-bookworm", "8.2-bookworm", "8.6-bookworm"):
            directory = self.root / "versions" / version
            directory.mkdir(parents=True)
            base = "debian:bookworm-slim" if version.startswith("8.1") else f"php:{version}"
            dockerfile = f"ARG BASE_IMAGE={base}\n"
            if version.startswith("8.1"):
                dockerfile += "ENV PHP_VERSION 8.1.9\n"
            (directory / "Dockerfile").write_text(dockerfile)
        (self.root / "Dockerfile").write_text("ARG BASE_IMAGE=php:8.6-bookworm\n")
        self.env = os.environ.copy()
        for variable in ("GITHUB_EVENT_NAME", "BASE_SHA", "HEAD_SHA"):
            self.env.pop(variable, None)
        self.env["PATH"] = f"{self.bin}{os.pathsep}{self.env['PATH']}"

    def run_script(self, name, *args):
        return subprocess.run(
            ["bash", str(SCRIPTS / name), *args],
            cwd=self.root,
            env=self.env,
            text=True,
            capture_output=True,
        )

    def command(self, name, body):
        path = self.bin / name
        path.write_text("#!/usr/bin/env bash\nset -eu\n" + body)
        path.chmod(0o755)

    def git(self, *args):
        return subprocess.check_output(
            ["git", *args], cwd=self.root, env=self.env, text=True,
        ).strip()

    def init_history(self):
        self.git("init", "--quiet")
        self.git("config", "user.name", "Workflow test")
        self.git("config", "user.email", "workflow@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("add", "Dockerfile", "versions")
        self.git("commit", "--quiet", "-m", "Initial image contexts")
        return self.git("rev-parse", "HEAD")

    def commit_files(self, *paths):
        self.git("add", "--all", "--", *paths)
        self.git("commit", "--quiet", "-m", "Change image files")
        return self.git("rev-parse", "HEAD")

    def changed_images(self, base, head, event="push"):
        result = self.run_script("changed-build-matrix.sh", base, head, event)
        self.assertEqual(result.returncode, 0, result.stderr)
        return [image["id"] for image in json.loads(result.stdout)]

    def test_changed_images_select_contexts_and_shared_changes(self):
        base = self.init_history()
        extension = self.root / "versions/8.6-bookworm/root/php-extensions.sh"
        extension.parent.mkdir()
        extension.write_text("version extensions\n")
        (self.root / "root").mkdir()
        (self.root / "root/php-extensions.sh").write_text("main extensions\n")
        head = self.commit_files("versions", "root")
        self.assertEqual(self.changed_images(base, head), ["main", "8.6-bookworm"])

        extension.write_text("updated version extensions\n")
        version_head = self.commit_files("versions")
        self.assertEqual(self.changed_images(head, version_head), ["8.6-bookworm"])
        (self.root / "tests/fixtures").mkdir(parents=True)
        (self.root / "tests/fixtures/check-extensions.php").touch()
        (self.root / "versions/8.1-bookworm/README.md").write_text("Documentation\n")
        fixture_head = self.commit_files("tests", "versions")
        self.assertEqual(self.changed_images(version_head, fixture_head), ["main"])
        (self.root / "tests/workflows").mkdir(parents=True)
        (self.root / "tests/workflows/test_example.py").touch()
        shared_head = self.commit_files("tests")
        self.assertEqual(
            self.changed_images(fixture_head, shared_head),
            ["main", "8.1-bookworm", "8.2-bookworm", "8.6-bookworm"],
        )

    def test_changed_images_ignore_docs_and_handle_renames_and_deletions(self):
        base = self.init_history()
        (self.root / "README.md").write_text("Documentation\n")
        docs_head = self.commit_files("README.md")
        self.assertEqual(self.changed_images(base, docs_head), [])
        self.git("mv", "versions/8.2-bookworm/Dockerfile", "versions/8.6-bookworm/old-Dockerfile")
        renamed_head = self.commit_files("versions")
        self.assertEqual(self.changed_images(docs_head, renamed_head), ["8.6-bookworm"])
        # A removed context is no longer buildable, but the rename destination is.
        self.git("mv", "versions/8.6-bookworm/old-Dockerfile", "versions/8.1-bookworm/extra-file")
        moved_head = self.commit_files("versions")
        self.assertEqual(self.changed_images(renamed_head, moved_head), ["8.1-bookworm", "8.6-bookworm"])
        self.git("rm", "versions/8.1-bookworm/extra-file")
        deleted_head = self.commit_files("versions")
        self.assertEqual(self.changed_images(moved_head, deleted_head), ["8.1-bookworm"])

    def test_changed_images_use_pr_merge_base_and_fall_back_on_missing_history(self):
        base = self.init_history()
        (self.root / "versions/8.6-bookworm/new-file").touch()
        head = self.commit_files("versions")
        self.git("checkout", "--quiet", "--detach", base)
        (self.root / "versions/8.2-bookworm/new-file").touch()
        target = self.commit_files("versions")
        self.assertEqual(self.changed_images(target, head, "pull_request"), ["8.6-bookworm"])
        self.assertEqual(
            self.changed_images("0" * 40, head),
            ["main", "8.1-bookworm", "8.2-bookworm", "8.6-bookworm"],
        )

    def test_resolved_matrix_filters_pushes_and_preserves_manual_selection(self):
        base = self.init_history()
        (self.root / "versions/8.6-bookworm/new-file").touch()
        head = self.commit_files("versions")
        self.command("docker", 'echo "sha256:' + "a" * 64 + '"\n')
        self.env.update({"GITHUB_EVENT_NAME": "push", "BASE_SHA": base, "HEAD_SHA": head})
        result = self.run_script("resolve-build-matrix.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([image["id"] for image in json.loads(result.stdout)], ["8.6-bookworm"])
        result = self.run_script("resolve-build-matrix.sh", "8.1-bookworm")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([image["id"] for image in json.loads(result.stdout)], ["8.1-bookworm"])
        self.env["BASE_SHA"] = head
        self.command("docker", "exit 1\n")
        result = self.run_script("resolve-build-matrix.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [])
        self.command("docker", 'echo "sha256:' + "a" * 64 + '"\n')
        self.env["GITHUB_EVENT_NAME"] = "workflow_dispatch"
        result = self.run_script("resolve-build-matrix.sh", "8.1-bookworm")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([image["id"] for image in json.loads(result.stdout)], ["8.1-bookworm"])

    def test_matrix_selection_and_unknown_version(self):
        result = self.run_script("build-matrix.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            [image["id"] for image in json.loads(result.stdout)],
            ["main", "8.1-bookworm", "8.2-bookworm", "8.6-bookworm"],
        )
        self.assertEqual(json.loads(result.stdout)[0]["context"], ".")
        result = self.run_script("build-matrix.sh", "8.6-bookworm, main")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([image["id"] for image in json.loads(result.stdout)], ["main", "8.6-bookworm"])
        self.assertNotEqual(self.run_script("build-matrix.sh", "dev").returncode, 0)
        self.assertNotEqual(self.run_script("build-matrix.sh", "missing").returncode, 0)

    def test_duplicate_short_tags_are_rejected(self):
        directory = self.root / "versions" / "8.1-trixie"
        directory.mkdir()
        (directory / "Dockerfile").touch()
        self.assertNotEqual(self.run_script("build-matrix.sh").returncode, 0)

    def test_build_matrix_pins_selected_upstream_images(self):
        digest = "sha256:" + "a" * 64
        self.command("docker", f'echo "{digest}"\n')
        result = self.run_script("resolve-build-matrix.sh", "8.1-bookworm,8.6-bookworm")
        self.assertEqual(result.returncode, 0, result.stderr)
        images = json.loads(result.stdout)
        self.assertEqual([image["id"] for image in images], ["8.1-bookworm", "8.6-bookworm"])
        self.assertEqual(images[0]["base"], f"debian:bookworm-slim@{digest}")
        self.assertEqual(images[1]["base"], f"php:8.6-bookworm@{digest}")
        self.command("docker", "exit 1\n")
        self.assertNotEqual(self.run_script("resolve-build-matrix.sh").returncode, 0)

    def test_published_tags_for_main_and_version(self):
        workflow = (ROOT / ".github" / "workflows" / "test_buildx_and_publish.yml").read_text()
        step = workflow.split("      - name: Calculate image tags\n", 1)[1]
        script = textwrap.dedent(step.split("        run: |\n", 1)[1].split("\n      - uses:", 1)[0])
        self.env.update({
            "DOCKERHUB_OWNER": "moodlehq",
            "GH_OWNER": "moodlehq",
            "REPOSITORY": "moodle-php-apache",
            "GITHUB_OUTPUT": str(self.root / "output"),
        })
        for version, tags in (
            ("main", ["main"]),
            ("8.6-bookworm", ["8.6-bookworm", "8.6"]),
        ):
            self.env["VERSION"] = version
            Path(self.env["GITHUB_OUTPUT"]).write_text("")
            result = subprocess.run(["bash", "-c", script], env=self.env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            output = Path(self.env["GITHUB_OUTPUT"]).read_text().splitlines()
            self.assertEqual(output, [
                "tags<<EOF",
                *[f"moodlehq/moodle-php-apache:{tag}" for tag in tags],
                *[f"ghcr.io/moodlehq/moodle-php-apache:{tag}" for tag in tags],
                "EOF",
            ])

    def test_rebuild_selection_and_errors(self):
        self.command(
            "docker",
            """digest=sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
case "$1" in
    pull) ;;
    buildx)
        if [[ "${FAIL_BASE:-}" == 1 ]]; then exit 1; fi
        echo "$digest" ;;
    image)
        if [[ "$3" == *":${UNLABELLED_TAG:-__none__}" ]]; then echo ""; exit 0; fi
        if [[ "$3" == *":${CHANGED_TAG:-__none__}" ]]; then echo old; exit 0; fi
        case "$3" in
            *:main|*:8.6-bookworm) base=php:8.6-bookworm ;;
            *:8.1-bookworm) base=debian:bookworm-slim ;;
            *:8.2-bookworm) base=php:8.2-bookworm ;;
            *) exit 1 ;;
        esac
        echo "$base@$digest" ;;
    run)
        case "$3" in
            *:main) echo "8.6.0-dev ${OLD_TIMEZONE:-2026.1}" ;;
            *:8.1-bookworm) echo "${PHP81_VERSION:-8.1.9} 2026.2" ;;
            *:8.2-bookworm) echo "8.2.10 ${OLD_TIMEZONE:-2026.1}" ;;
            *:8.6-bookworm) echo "8.6.0-dev 2026.2" ;;
            *) exit 1 ;;
        esac ;;
    *) exit 1 ;;
esac
""",
        )
        self.command(
            "curl",
            """if [[ "${FAIL_CURL:-}" == 1 ]]; then exit 1; fi
case "${*: -1}" in
    *timezonedb/stable.txt) echo '2026.2' ;;
    *hub.docker.com*)
        if [[ "${REGISTRY_FAILURE:-}" == 1 ]]; then echo 503
        elif [[ "${*: -1}" == *"/${MISSING_TAG:-__none__}" ]]; then echo 404
        else echo 200
        fi ;;
    *version=8.1) echo '{"version":"8.1.10"}' ;;
    *version=8.2) echo "{\\"version\\":\\"${LATEST_PHP82:-8.2.10}\\"}" ;;
    *) exit 1 ;;
esac
""",
        )
        result = self.run_script("check-rebuilds.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "main,8.2-bookworm")
        self.assertIn("pinned PHP source", result.stderr)
        self.env["OLD_TIMEZONE"] = "2026.2"
        result = self.run_script("check-rebuilds.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "")
        self.env["CHANGED_TAG"] = "8.6-bookworm"
        result = self.run_script("check-rebuilds.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "8.6-bookworm")
        del self.env["CHANGED_TAG"]
        self.env["UNLABELLED_TAG"] = "8.1-bookworm"
        result = self.run_script("check-rebuilds.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "8.1-bookworm")
        del self.env["UNLABELLED_TAG"]
        self.env["LATEST_PHP82"] = "8.2.11"
        result = self.run_script("check-rebuilds.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "8.2-bookworm")
        del self.env["LATEST_PHP82"]
        del self.env["OLD_TIMEZONE"]
        self.env["PHP81_VERSION"] = "8.1.8"
        result = self.run_script("check-rebuilds.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "main,8.1-bookworm,8.2-bookworm")
        del self.env["PHP81_VERSION"]
        self.env["MISSING_TAG"] = "8.6-bookworm"
        result = self.run_script("check-rebuilds.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "main,8.2-bookworm,8.6-bookworm")
        self.env["FAIL_BASE"] = "1"
        self.assertNotEqual(self.run_script("check-rebuilds.sh").returncode, 0)
        del self.env["FAIL_BASE"]
        self.env["REGISTRY_FAILURE"] = "1"
        self.assertNotEqual(self.run_script("check-rebuilds.sh").returncode, 0)
        del self.env["REGISTRY_FAILURE"]
        self.env["FAIL_CURL"] = "1"
        self.assertNotEqual(self.run_script("check-rebuilds.sh").returncode, 0)

    def test_legacy_image_uses_legacy_fixtures_and_patch_check(self):
        self.env["DOCKER_LOG"] = str(self.root / "docker.log")
        self.command(
            "docker",
            """echo "$*" >> "$DOCKER_LOG"
case "$1" in
    run) echo container-id ;;
    port) echo 127.0.0.1:1234 ;;
esac
""",
        )
        self.command("curl", "exit 0\n")
        result = self.run_script("test-image.sh", str(ROOT / "versions" / "8.1-bookworm"), "image")
        self.assertEqual(result.returncode, 0, result.stderr)
        log = Path(self.env["DOCKER_LOG"]).read_text()
        self.assertIn("8.1-bookworm/tests/fixtures:/var/www/html", log)
        self.assertIn("php /var/www/html/check-php-patches.php", log)
        self.assertNotIn("/srv/moodle", log)
        self.assertIn("rm -f", log)

    def test_http_checks_retry_connection_reset_during_startup(self):
        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.recv(4096)
                self.server.requests += 1
                if self.server.requests == 1:
                    self.request.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                    self.request.close()
                else:
                    self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nOK")

        server = socketserver.TCPServer(("127.0.0.1", 0), Handler)
        server.requests = 0
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.env["TEST_PORT"] = str(server.server_address[1])
        self.env["NO_PROXY"] = "127.0.0.1,localhost"
        self.command(
            "docker",
            """case "$1" in
    port) echo "127.0.0.1:$TEST_PORT" ;;
esac
""",
        )
        result = self.run_script("test-image.sh", str(ROOT / "versions" / "8.1-bookworm"), "image")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(server.requests, 3)

    def test_http_checks_fail_on_persistent_reset_or_http_error(self):
        self.env["CURL_LOG"] = str(self.root / "curl.log")
        self.command("docker", 'if [[ "$1" == port ]]; then echo 127.0.0.1:1234; fi\n')
        self.command("curl", 'echo request >> "$CURL_LOG"\nexit "$CURL_STATUS"\n')
        self.command("sleep", "exit 0\n")
        for status, attempts in ((56, 11), (22, 1)):
            with self.subTest(status=status):
                Path(self.env["CURL_LOG"]).write_text("")
                self.env["CURL_STATUS"] = str(status)
                result = self.run_script("test-image.sh", str(ROOT / "versions" / "8.1-bookworm"), "image")
                self.assertEqual(result.returncode, status)
                self.assertEqual(len(Path(self.env["CURL_LOG"]).read_text().splitlines()), attempts)


if __name__ == "__main__":
    unittest.main()
