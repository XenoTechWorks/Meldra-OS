# SPDX-License-Identifier: GPL-2.0-only
"""Kbuild: recipes, build order, the sealed checks, and a whole build from a local source."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

from kiln.cli import build as pack
from kbuild import build as builder
from kbuild import cli
from kbuild.packages import Layered, Local, PackageError, closure
from kbuild.recipe import RecipeError, detect_system, guess_name_version, load, template

SHA = "0" * 64


def write_recipe(directory: Path, name: str, body: str) -> Path:
    path = directory / name / "recipe.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def fake_package(output: Path, name: str, version: str, dependencies=(), files: dict[str, bytes] | None = None):
    unit = output / f".{name}"
    (unit / "root").mkdir(parents=True)
    for relative, data in (files or {}).items():
        target = unit / "root" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    deps = ", ".join(f'"{d}"' for d in dependencies)
    (unit / "KILN.toml").write_text(f'[package]\nname = "{name}"\nversion = "{version}"\n'
                                    f'architecture = "x86_64"\ndependencies = [{deps}]\n', encoding="utf-8")
    pack(unit, output / f"{name}-{version}.kiln")
    shutil.rmtree(unit)


class RecipeTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.directory)

    def test_template_is_a_valid_recipe(self):
        for system in ("meson", "cmake", "autotools", "make", "script"):
            path = write_recipe(self.directory, "demo", template(
                "demo", "1.2.3", "https://example.org/demo-1.2.3.tar.xz", SHA, system))
            recipe = load(path)
            self.assertEqual(recipe.system, system)
            self.assertEqual(recipe.url, "https://example.org/demo-1.2.3.tar.xz")
            self.assertIn("{version}", path.read_text())   # the template keeps the url version-independent

    def test_source_path_names_folders_of_the_repository(self):
        # recipes/<name>/recipe.toml inside a tree: source.path names folders of that tree.
        tree = self.directory / "tree"
        (tree / "update").mkdir(parents=True)
        body = ('[package]\nname = "own"\nversion = "0.1.0"\n[source]\npath = {path}\n'
                '[build]\nsystem = "script"\nscript = "true"\n')
        recipe = load(write_recipe(tree / "recipes", "own", body.format(path='"update"')))
        self.assertEqual(recipe.paths, ["update"])
        for bad in ('"../etc"', '"missing"', '"/etc"', '["update", 3]'):
            with self.assertRaises(RecipeError, msg=bad):
                load(write_recipe(tree / "recipes", "own", body.format(path=bad)))

    def test_every_problem_is_reported(self):
        path = write_recipe(self.directory, "bad", '[package]\nname = "Bad Name"\nversion = "x"\n'
                            '[source]\nurl = "http://insecure/a.tar.gz"\nsha256 = "abc"\n'
                            '[build]\nsystem = "scons"\ncolour = "red"\n')
        with self.assertRaises(RecipeError) as raised:
            load(path)
        message = str(raised.exception)
        for expected in ("package.name", "package.version", "https://", "sha256", "build.system",
                         "unknown setting build.colour"):
            self.assertIn(expected, message)

    def test_name_must_match_folder(self):
        path = write_recipe(self.directory, "one", template("two", "1", "https://e.org/two-1.tar.gz", SHA, "make"))
        with self.assertRaisesRegex(RecipeError, "recipe is in one/"):
            load(path)

    def test_guess_name_and_version(self):
        self.assertEqual(guess_name_version("https://h.dev/htop-3.4.1.tar.xz"), ("htop", "3.4.1"))
        self.assertEqual(guess_name_version("https://e.org/x/jq-1.8.1.tar.gz"), ("jq", "1.8.1"))
        self.assertEqual(guess_name_version("https://e.org/lib_foo_2.0.tgz"), ("lib_foo", "2.0"))
        self.assertEqual(guess_name_version("https://github.com/acme/widget/archive/v2.5.tar.gz"), ("widget", "2.5"))

    def test_detect_system(self):
        source = self.directory / "src"
        source.mkdir()
        self.assertEqual(detect_system(source), "script")
        (source / "Makefile").write_text("")
        self.assertEqual(detect_system(source), "make")
        (source / "CMakeLists.txt").write_text("")
        self.assertEqual(detect_system(source), "cmake")
        (source / "configure.ac").write_text("")
        self.assertEqual(detect_system(source), "autotools")
        (source / "meson.build").write_text("")
        self.assertEqual(detect_system(source), "meson")

    def test_build_order_and_circles(self):
        a = load(write_recipe(self.directory, "a", template("a", "1", "https://e.org/a-1.tar.gz", SHA, "make")
                              .replace('dependencies = ["glibc"]', 'dependencies = ["glibc", "b"]')))
        b = load(write_recipe(self.directory, "b", template("b", "1", "https://e.org/b-1.tar.gz", SHA, "make")))
        order = cli.build_order([a, b], {"a": a, "b": b})
        self.assertEqual([r.name for r in order], ["b", "a"])
        b.dependencies.append("a")
        with self.assertRaisesRegex(RecipeError, "circle"):
            cli.build_order([a, b], {"a": a, "b": b})


class PackageSourceTests(unittest.TestCase):
    def test_newest_version_and_layering(self):
        with tempfile.TemporaryDirectory() as temporary:
            pool, fresh = Path(temporary) / "pool", Path(temporary) / "fresh"
            pool.mkdir()
            fresh.mkdir()
            fake_package(pool, "glibc", "2.44", files={"usr/lib64/libc.so.6": b"not really"})
            fake_package(pool, "zlib", "1.3.9")
            fake_package(pool, "zlib", "1.3.10", ("glibc",))
            local = Local(pool)
            self.assertEqual(local.version("zlib"), "1.3.10")
            self.assertEqual(closure(local, ["zlib"]), ["glibc", "zlib"])
            fake_package(fresh, "app", "1.0", ("zlib",), files={"usr/bin/app": b"x"})
            layered = Layered(Local(fresh), local)
            self.assertEqual(closure(layered, ["app"]), ["glibc", "zlib", "app"])
            with self.assertRaisesRegex(PackageError, "not available"):
                closure(local, ["missing"])


class MemoryTests(unittest.TestCase):
    def test_jobs_follow_memory(self):
        from unittest import mock
        with mock.patch.object(builder, "available_memory", return_value=5 << 30), \
                mock.patch("os.cpu_count", return_value=24):
            self.assertEqual(builder.default_jobs(), 2)        # 5 GiB free: two jobs, not 24
        with mock.patch.object(builder, "available_memory", return_value=64 << 30), \
                mock.patch("os.cpu_count", return_value=24):
            self.assertEqual(builder.default_jobs(), 12)       # plenty free: half the threads

    def test_build_stops_when_memory_runs_low(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as temporary:
            log = builder.Log(Path(temporary) / "build.log")
            with mock.patch.object(builder, "LOW_MEMORY", 1 << 62):      # "always low"
                with self.assertRaisesRegex(builder.BuildError, "running out of memory"):
                    log.run(["sleep", "30"], Path(temporary), {"PATH": "/usr/bin:/bin"})
            log.close()


@unittest.skipUnless(shutil.which("gcc") and shutil.which("readelf"), "needs gcc and readelf")
class SealTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.directory)

    def test_symbol_versions_from_a_different_library_are_caught(self):
        # A library that defines version V1, a program linked against it, then the "Meldra" copy without it.
        work = self.directory
        (work / "lib.c").write_text("int answer(void) { return 42; }\n")
        (work / "lib.map").write_text("V1 { global: answer; local: *; };\n")
        (work / "main.c").write_text("int answer(void);\nint main(void) { return answer() - 42; }\n")
        built = work / "built/usr/lib"
        built.mkdir(parents=True)
        subprocess.run(["gcc", "-shared", "-fPIC", "-Wl,-soname,libanswer.so.1", f"-Wl,--version-script={work}/lib.map",
                        "-o", str(built / "libanswer.so.1"), str(work / "lib.c")], check=True)
        (built / "libanswer.so").symlink_to("libanswer.so.1")
        subprocess.run(["gcc", "-o", str(work / "program"), str(work / "main.c"), f"-L{built}", "-lanswer"], check=True)
        self.assertEqual(builder.foreign_versions(work / "program", [work / "built"]), [])
        plain = work / "plain/usr/lib"
        plain.mkdir(parents=True)
        subprocess.run(["gcc", "-shared", "-fPIC", "-Wl,-soname,libanswer.so.1", "-o", str(plain / "libanswer.so.1"),
                        str(work / "lib.c")], check=True)
        self.assertEqual(builder.foreign_versions(work / "program", [work / "plain"]), ["libanswer.so.1 (V1)"])


@unittest.skipUnless(all(shutil.which(t) for t in ("gcc", "readelf", "patch", "strip")), "needs a toolchain")
class WholeBuildTests(unittest.TestCase):
    """A script recipe from a file:// source with a patch, against a fake package pool."""

    def setUp(self):
        self.directory = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.directory)

    def make_source(self) -> tuple[Path, str]:
        archive = self.directory / "hello-1.0.tar.gz"
        with tarfile.open(archive, "w:gz") as bundle:
            data = b'#!/bin/sh\necho "hello from Meldra"\n'
            info = tarfile.TarInfo("hello-1.0/hello")
            info.size, info.mode = len(data), 0o755
            bundle.addfile(info, io.BytesIO(data))
        return archive, hashlib.sha256(archive.read_bytes()).hexdigest()

    def settings(self, output: Path, pool: Path) -> builder.Settings:
        return builder.Settings(work=self.directory / "work", sources=self.directory / "sources",
                                logs=self.directory / "logs", output=output, packages=Local(pool), jobs=2)

    def test_build_patch_check_and_pack(self):
        archive, checksum = self.make_source()
        pool = self.directory / "pool"
        pool.mkdir()
        fake_package(pool, "glibc", "2.44", files={"usr/lib64/libc.so.6": b"not really"})
        recipes = self.directory / "recipes"
        path = write_recipe(recipes, "hello", f'''[package]
name = "hello"
version = "1.0"
summary = "Says hello"
[source]
url = "file://{self.directory}/hello-{{version}}.tar.gz"
sha256 = "{checksum}"
[build]
system = "script"
dependencies = ["glibc"]
expect = ["usr/bin/hello", "etc/hello.conf"]
script = 'install -Dm755 "$SRC/hello" "$DESTDIR/usr/bin/hello"'
post-install = 'mkdir -p "$DESTDIR/etc" && echo greeting=on > "$DESTDIR/etc/hello.conf"'
''')
        (path.parent / "patches").mkdir()
        (path.parent / "patches/01-cheer.patch").write_text(
            "--- a/hello\n+++ b/hello\n@@ -1,2 +1,2 @@\n #!/bin/sh\n-echo \"hello from Meldra\"\n+echo \"hello from Meldra!\"\n")
        output = self.directory / "out"
        package = builder.build(load(path), self.settings(output, pool))
        self.assertEqual(package, output / "hello-1.0.kiln")
        with tarfile.open(package) as bundle:
            names = bundle.getnames()
            manifest = bundle.extractfile("KILN.toml").read().decode()
            script = bundle.extractfile("root/usr/bin/hello").read().decode()
        self.assertIn("root/etc/hello.conf", names)
        self.assertIn('summary = "Says hello"', manifest)
        self.assertIn('dependencies = ["glibc"]', manifest)
        self.assertIn("Meldra!", script)                       # the patch was applied
        self.assertFalse((self.directory / "work/hello").exists())   # cleaned up after a good build

    def test_wrong_checksum_and_missing_files_fail(self):
        archive, checksum = self.make_source()
        pool = self.directory / "pool"
        pool.mkdir()
        fake_package(pool, "glibc", "2.44", files={"usr/lib64/libc.so.6": b"not really"})
        body = f'''[package]
name = "hello"
version = "1.0"
[source]
url = "file://{archive}"
sha256 = "{'1' * 64}"
[build]
system = "script"
dependencies = ["glibc"]
expect = ["usr/bin/hello"]
script = 'mkdir -p "$DESTDIR/usr/local/bin" && cp "$SRC/hello" "$DESTDIR/usr/local/bin/"'
'''
        path = write_recipe(self.directory / "recipes", "hello", body)
        with self.assertRaisesRegex(builder.BuildError, "does not match source.sha256"):
            builder.build(load(path), self.settings(self.directory / "out", pool))
        path.write_text(body.replace("1" * 64, checksum))
        with self.assertRaises(builder.BuildError) as raised:
            builder.build(load(path), self.settings(self.directory / "out", pool))
        self.assertIn("expected file is missing: usr/bin/hello", str(raised.exception))
        self.assertIn("/usr/local", str(raised.exception))
        self.assertFalse((self.directory / "out/hello-1.0.kiln").exists())


if __name__ == "__main__":
    unittest.main()


class ArchImportTests(unittest.TestCase):
    """The parts of `kbuild import` that read Arch's packaging (no network)."""

    def test_srcinfo_sections(self):
        from kbuild.arch import parse_srcinfo
        text = ("pkgbase = demo\n\tpkgver = 1.0\n\tdepends = glibc\n\tsource = demo-1.0.tar.gz\n"
                "\nsha256sums = abc\npkgname = demo\n\tdepends = zlib\n\npkgname = demo-docs\n\tdepends = demo\n")
        info = parse_srcinfo(text, "demo")
        self.assertEqual(info["pkgver"], ["1.0"])
        self.assertEqual(info["depends"], ["zlib"])          # the package's own section wins
        self.assertEqual(parse_srcinfo(text, "demo-docs")["depends"], ["demo"])

    def test_git_sources_become_archives(self):
        from kbuild.arch import git_archive
        self.assertEqual(git_archive("git+https://github.com/tmux/tmux.git#tag=3.8a"),
                         "https://github.com/tmux/tmux/archive/3.8a.tar.gz")
        self.assertEqual(git_archive("git+https://gitlab.com/gnuwget/wget.git?signed#tag=v1.25.0"),
                         "https://gitlab.com/gnuwget/wget/-/archive/v1.25.0/wget-v1.25.0.tar.gz")
        self.assertIsNone(git_archive("git+https://git.example.org/x.git#branch=main"))

    def test_options_from_pkgbuild(self):
        from kbuild.arch import options_from_pkgbuild
        pkgbuild = ('build() {\n  cd "$pkgname-$pkgver"\n  ./configure --prefix=/usr --sysconfdir=/etc \\\n'
                    '    --enable-sixel --with-x="$x" --disable-static\n  make\n}\n')
        self.assertEqual(options_from_pkgbuild(pkgbuild), ("autotools", ["--enable-sixel", "--disable-static"]))
        system, options = options_from_pkgbuild('build() {\n  cmake -B build -S src -DFOO_TESTS=ON -DX=1\n}\n')
        self.assertEqual((system, options), ("cmake", ["-DFOO_TESTS=OFF", "-DX=1"]))

    def test_names(self):
        from kbuild.arch import meldra_name
        self.assertEqual(meldra_name("gcc-libs"), "gcc-runtime")
        self.assertEqual(meldra_name("util-linux-libs"), "util-linux")
        self.assertEqual(meldra_name("zlib>=1.3"), "zlib")
        self.assertIsNone(meldra_name("libncursesw.so"))
        self.assertIsNone(meldra_name("systemd-libs"))
