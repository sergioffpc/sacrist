"""The form of the help and of the mistakes of the command line.

`docs/design.md` has the conventions, under "The command line".
"""

import argparse
import itertools
from typing import NoReturn


class Parser(argparse.ArgumentParser):
    """A parser with the help of sacrist in place of that of argparse.

    It needs a `usage`, and shows the groups of arguments that have any, in
    the order in which they were added. Each help is a single line.
    """

    def format_usage(self) -> str:
        """Returns the line that says how to call the command."""
        return f"Usage: {self.usage}\n"

    def format_help(self) -> str:
        """Returns the whole help of the command."""
        blocks = [f"{self.description}\n", self.format_usage()]
        for group in self._action_groups:
            rows = list(
                itertools.chain.from_iterable(map(_rows, group._group_actions))
            )
            if rows:
                width = max(len(name) for name, _ in rows)
                blocks.append(
                    f"{group.title}:\n"
                    + "".join(
                        f"  {name:{width}}  {text}\n" for name, text in rows
                    )
                )
        if self.epilog:
            blocks.append(f"{self.epilog}\n")
        return "\n".join(blocks)

    def error(self, message: str) -> NoReturn:
        """Ends sacrist because of a mistake in its arguments.

        Args:
            message: What the mistake is.
        """
        self.exit(
            2,
            f"error: {message}\n\n{self.format_usage()}\n"
            "For more information, try '--help'.\n",
        )


def _rows(action: argparse.Action) -> list[tuple[str, str]]:
    """Returns the rows of the help for an argument.

    Args:
        action: The argument, or the commands.

    Returns:
        The name and the description in each row. The commands have a row
        each, and any other argument has one.
    """
    if isinstance(action, argparse._SubParsersAction):
        return [
            (command.dest, command.help or "")
            for command in action._get_subactions()
        ]
    name = ", ".join(action.option_strings) or str(action.metavar)
    if action.option_strings:
        if len(action.option_strings) == 1:
            # The long names are in a column, with and without a short one.
            name = f"    {name}"
        if action.metavar:
            name += f" {action.metavar}"
    text = action.help or ""
    if action.choices:
        values = ", ".join(map(str, action.choices))
        text += f" [default: {action.default}] [possible values: {values}]"
    return [(name, text)]
