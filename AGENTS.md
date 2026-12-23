# Rules for agents

Read `README.md` first. It gives the design, the layout and the check commands.

## Toolchain

- Use Python 3.13 or later.
- The code runs only on Linux. On macOS, run mypy with `--platform linux`.

## Design

- Read the machine only in `truenas_pyenclosure/snapshot/take.py`. The code in
  `truenas_pyenclosure/resolve.py`, `bays.py` and `nvme_bays.py` does no I/O. The code that turns a light on or off
  is the only other code that talks to the hardware.
- Only copy in `truenas_pyenclosure/snapshot/take.py`. Put the code that gives a meaning to the copy in
  `truenas_pyenclosure/snapshot/parse.py`, because the captures test that code.
- Do not write the name of a platform outside `truenas_pyenclosure/platforms` and
  `truenas_pyenclosure/identify`. If shared code needs to know something about a
  platform, add a field to the entry.
- Keep the entries free of code. An entry has only data and the quirks that it lists. The code of the quirks is in
  `truenas_pyenclosure/platforms/quirks.py`.
- Give each bay one slot number. Do not add a second number for the status, the drive
  or the light. The exception is a quirk with `status_slots`, which keeps an answer that
  `enclosure2.query` already gives.
- Do not change the bay number or the slot number of a bay without a test on that
  hardware. The platform and QE teams test these numbers by hand, so a number that
  looks wrong is usually right.
- When it is not certain which drive is in a bay, leave the bay out and report a problem.
  Do not guess, because the user pulls drives by these numbers. The exception is a guess
  that `enclosure2.query` already makes, because its answer must not change.
- Do not let one broken enclosure hide the others. Report it as a problem in the
  result.
- Do not write to a log. The caller decides what to log.
- middleware makes the response of `enclosure2.query` from the result of this library,
  and API users depend on each value of it. If a change makes a value different, say
  so in the pull request.

## Capture tool

- `tools/capture.py` is not part of the library. It is one file that runs alone on a released TrueNAS version, so use
  only the standard library in it and keep it able to run on Python 3.11.
- It can call `ioctl`, start `midclt` and read the machine. The rules against these are for the library.
- It must send only read commands.
- If the library needs something new from the machine, add it to this tool in the same change.

## Quirks

- Use a quirk when the hardware or the firmware reports something wrong, or when
  `enclosure2.query` has an answer that the rest of the entry does not give. A layout
  that is different is data.
- Give each quirk a name and a reason. The reason says what is wrong and the platform
  and firmware on which it was seen.
- Add a capture for each quirk, with a test that fails without the quirk.

## Code

- Use only the Python standard library, truenas_pydisk and truenas_pyipmi.
- Do not start another program.
- Keep each file at 500 lines or less. If a file has too many lines, split the code.
- Do not start the name of a module level variable, constant, function or method
  with an underscore.
- Write the name of a module level constant in capitals. A logger and a type alias
  are exceptions.
- Give each module that has public names an `__all__` tuple. Put every name that
  the module defines in it, and every name that other modules import from it.
  Test modules do not need an `__all__` tuple.
- Give each module level variable that is not a string or number constant an
  immutable type. Use a tuple, a frozenset or a MappingProxyType.
- Make each dataclass frozen, slotted and keyword-only.
- Make a function that sends a command to a device take an open file descriptor from
  the caller.
- Send SCSI commands through truenas_pydisk and IPMI commands through truenas_pyipmi.
  Do not call `ioctl` in this library.
- Put the numbers of the SES standard and the kernel in
  `truenas_pyenclosure/constants.py`. Get the values from the kernel headers or the
  specification and not from memory.
- Keep the code that parses bytes apart from the code that talks to the device, so that
  a test can parse bytes without a device.
- Return numbers as numbers. Keep the functions that make the text of `enclosure2.query` apart from the functions that
  decode the numbers.
- Check the length of each page before you parse it. An enclosure can send a page that
  is too short, or a page with more bytes than its contents.
- Export the public names of each package from its `__init__.py`. Other projects
  import from the package and not from its modules.
- Inside the library, import a name from the module that defines it and not from a
  package `__init__.py`. This prevents import cycles between packages.
- Do not put a docstring at the top of a module.
- Use absolute imports, also in the same package.
- Use `from __future__ import annotations` in each file. Use `dict`, `list`, `set`
  and `X | None` in annotations.
- Before you rename or remove a public name, search `middleware` for it.

## Tests

- Do not send a command to real hardware from `pytest`. Use the captures in
  `tests/captures`.
- Add a capture with each new platform. A change for one platform must not change the
  result of another capture.
- Do not change the expected result of a capture to make a test pass. Find the reason
  for the difference first.
- This repository is public. Add a capture only with `tools/scrub.py`, and read the
  result before you commit it. The tool keeps the order of the SAS addresses, because
  the order decides which device is first on some platforms.
- Do not add a capture that has a product whose name is not in the public middleware
  repository. Do not write the name of such a product anywhere in this repository.
- Make sure that each new test finds the problem that it is for. Break the code,
  see the test fail, and then put the code back.
- Before each commit, run `ruff check`, `ruff format --check`, `mypy`,
  `mypy --platform linux` and `pytest`.
- The version in `pyproject.toml` and the version of the first entry in
  `debian/changelog` must be the same. `tests/test_version.py` checks this.

## Claims

- Check each claim against the source before you write it in code, a comment, a
  commit message or a report.
- Write that an enclosure behaves in some way only when you saw it. Name the platform
  on which you saw it.
- When you did not see it, write that you expect it and give the reason.
- Cite the SES standard by its section and the kernel by its file.

## Commits

- Write a short subject. Wrap the body at 72 columns.
- Say what changed and why the old behavior was wrong.
- Do not add attribution trailers, tool names or model names.
- Do not use colons, semicolons or em dashes in commit messages and pull
  request descriptions.

## Writing

Use ASD-STE100 Simplified Technical English and plain English in comments, docstrings, commit messages and documentation.

- Write few comments. Write a comment only for complex logic or a decision
  that is not clear.
- Use plain words.
- Use American spelling, such as behavior, color, center and canceled.
- Keep each thought in one complete sentence rather than breaking it into
  short sentences or fragments.
- Do not glue separate thoughts into one sentence with commas, colons or
  semicolons.
- Leave out asides and clauses that the reader does not need.
- Do not repeat what the code says. Leave out history and figures from a
  single run.
