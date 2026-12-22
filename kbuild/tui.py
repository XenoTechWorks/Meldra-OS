# SPDX-License-Identifier: GPL-2.0-only
"""`kbuild` on a terminal: a full-screen recipe browser.

The list shows every recipe with its version and whether its package is built; the panel below shows the
highlighted recipe. Keys: arrows move, b builds the highlighted recipe, B builds every recipe that is not built,
e edits the recipe (in $EDITOR, nano by default), l shows its last build log, n makes a new recipe from a URL,
c checks every recipe, r reloads, q leaves. Builds run on the normal screen, with the same output as
`kbuild build`, and the browser comes back afterwards.
"""

from __future__ import annotations

import curses
import os
import subprocess

from kbuild import cli
from kbuild.recipe import Recipe

HELP = " ↑↓ move  b build  B build all unbuilt  e edit  l log  n new  c check  r reload  q quit "


class Browser:
    def __init__(self, paths: cli.Paths):
        self.paths = paths
        self.selected = 0
        self.top = 0
        self.status = ""
        self.reload()

    def reload(self) -> None:
        self.recipes, problems = cli.load_all(self.paths)
        self.states = {recipe.name: cli.built_state(recipe, self.paths) for recipe in self.recipes}
        self.selected = min(self.selected, max(len(self.recipes) - 1, 0))
        if problems:
            self.status = f"{len(problems)} recipe(s) have problems: press c to see them"

    @property
    def current(self) -> Recipe | None:
        return self.recipes[self.selected] if self.recipes else None

    # --- drawing ---

    def draw(self, screen) -> None:
        screen.erase()
        height, width = screen.getmaxyx()
        title = f" Kbuild: Meldra package recipes ({self.paths.recipes}) "
        screen.addnstr(0, 0, title.ljust(width), width, curses.color_pair(1) | curses.A_BOLD)
        list_height = max(3, (height - 4) // 2)
        if not self.recipes:
            screen.addnstr(2, 2, "No recipes yet. Press n and give a release archive's URL to make one.", width - 3)
        name_width = max([len(r.name) for r in self.recipes] + [6])
        version_width = max([len(r.version) for r in self.recipes] + [7])
        header = f"  {'Recipe':<{name_width}}  {'Version':<{version_width}}  {'System':<9}  {'State':<11}  Summary"
        screen.addnstr(1, 0, header.ljust(width), width, curses.A_BOLD | curses.A_UNDERLINE)
        if self.selected < self.top:
            self.top = self.selected
        if self.selected >= self.top + list_height:
            self.top = self.selected - list_height + 1
        for row, recipe in enumerate(self.recipes[self.top:self.top + list_height]):
            index = self.top + row
            state = self.states[recipe.name]
            line = (f"  {recipe.name:<{name_width}}  {recipe.version:<{version_width}}  {recipe.system:<9}  "
                    f"{state:<11}  {recipe.summary}")
            attribute = curses.A_REVERSE if index == self.selected else 0
            screen.addnstr(2 + row, 0, line.ljust(width), width, attribute)
            column = 2 + name_width + 2 + version_width + 2 + 9 + 2
            if column < width and index != self.selected:
                colour = curses.color_pair(2) if state == "built" else curses.color_pair(3)
                screen.addnstr(2 + row, column, state, width - column, colour)
        recipe = self.current
        panel = 3 + list_height
        if recipe and panel < height - 2:
            screen.hline(panel - 1, 0, curses.ACS_HLINE, width)
            details = [("Source", recipe.url or "(the build script)"),
                       ("Depends on", ", ".join(recipe.dependencies) or "nothing"),
                       ("Build depends", ", ".join(recipe.build_dependencies) or "nothing"),
                       ("Options", " ".join(recipe.options) or "none"),
                       ("Patches", ", ".join(p.name for p in recipe.patches) or "none"),
                       ("License", recipe.license or "-"), ("Homepage", recipe.homepage or "-"),
                       ("Package", f"{recipe.archive_name} ({self.states[recipe.name]})"),
                       ("Recipe file", str(recipe.path))]
            for row, (key, value) in enumerate(details):
                if panel + row >= height - 2:
                    break
                screen.addnstr(panel + row, 2, f"{key:<13}", width - 3, curses.A_BOLD)
                screen.addnstr(panel + row, 16, value, max(0, width - 17))
        if self.status:
            screen.addnstr(height - 2, 0, f" {self.status}".ljust(width), width, curses.color_pair(3))
        screen.addnstr(height - 1, 0, HELP.ljust(width - 1), width - 1, curses.color_pair(1))
        screen.refresh()

    def prompt(self, screen, question: str) -> str:
        height, width = screen.getmaxyx()
        screen.addnstr(height - 2, 0, f" {question} ".ljust(width), width, curses.A_BOLD)
        curses.echo()
        curses.curs_set(1)
        try:
            answer = screen.getstr(height - 2, min(len(question) + 2, width - 2), 400).decode(errors="replace")
        finally:
            curses.noecho()
            curses.curs_set(0)
        return answer.strip()

    # --- actions on the normal screen ---

    def outside(self, action) -> None:
        curses.def_prog_mode()
        curses.endwin()
        try:
            result = action()
            if result is not None:
                input("\nPress Enter to go back to the recipe list...")
        except KeyboardInterrupt:
            print()
        finally:
            curses.reset_prog_mode()
        self.reload()

    def command(self, *argv: str):
        def run():
            return cli.main(["--output", str(self.paths.output), *argv])
        return run

    def edit(self) -> None:
        recipe = self.current
        if recipe:
            editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "nano"
            self.outside(lambda: subprocess.run([editor, str(recipe.path)]) and None)
            self.status = f"edited {recipe.path}"

    def show_log(self) -> None:
        recipe = self.current
        if not recipe:
            return
        log = self.paths.logs / f"{recipe.name}-{recipe.version}.log"
        if not log.is_file():
            self.status = f"{recipe.name} {recipe.version} has not been built yet (no log)"
            return
        pager = os.environ.get("PAGER") or "less"
        if pager == "less":
            self.outside(lambda: subprocess.run([pager, "+G", str(log)]) and None)
        else:     # a pager that does not wait: ask for Enter before going back
            self.outside(lambda: subprocess.run([pager, str(log)]))

    def loop(self, screen) -> None:
        curses.curs_set(0)
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(2, curses.COLOR_GREEN, -1)
        curses.init_pair(3, curses.COLOR_YELLOW, -1)
        while True:
            self.draw(screen)
            key = screen.getch()
            self.status = ""
            if key in (ord("q"), 27):
                return
            if key in (curses.KEY_DOWN, ord("j")) and self.selected < len(self.recipes) - 1:
                self.selected += 1
            elif key in (curses.KEY_UP, ord("k")) and self.selected > 0:
                self.selected -= 1
            elif key == curses.KEY_NPAGE:
                self.selected = min(len(self.recipes) - 1, self.selected + 10)
            elif key == curses.KEY_PPAGE:
                self.selected = max(0, self.selected - 10)
            elif key == ord("b") and self.current:
                self.outside(self.command("build", self.current.name))
            elif key == ord("B"):
                unbuilt = [r.name for r in self.recipes if self.states[r.name] != "built"]
                if unbuilt:
                    self.outside(self.command("build", *unbuilt))
                else:
                    self.status = "every recipe is built"
            elif key == ord("c"):
                self.outside(self.command("check"))
            elif key == ord("e"):
                self.edit()
            elif key == ord("l"):
                self.show_log()
            elif key == ord("n"):
                url = self.prompt(screen, "Release archive URL (empty to cancel):")
                if url:
                    self.outside(self.command("new", url))
            elif key == ord("r"):
                self.reload()
                self.status = "reloaded"
            elif key == curses.KEY_RESIZE:
                pass


def run(paths: cli.Paths) -> int:
    curses.wrapper(Browser(paths).loop)
    return 0

