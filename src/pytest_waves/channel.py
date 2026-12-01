"""Channel: carries values between the controller and the workers of a parallel run.

pytest-xdist offers no public way to send them, so they are files in a
temporary directory that lasts as long as the session (section 2 of
docs/design/pytest-waves-architecture.md).  The directory is on the
controller's machine, so the workers have to run on that machine as well.

So far, the channel carries the result of each worker's collection: its
classification, or the configuration error it found.  The verdicts for the
waves will be added in stage 4 of section 7.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

import pytest

from pytest_waves.classify import Classification, Group


class Channel:
    """The channel, kept in its directory.

    Throughout, ``worker`` is the number that the controller gave a worker
    when it started it.
    """

    def __init__(self, directory: str | os.PathLike[str]) -> None:
        #: The controller gives it to the workers.
        self.directory = Path(directory)

    @classmethod
    def create(cls) -> Channel:
        """Create the channel in a new directory.  The controller does this once per session."""
        return cls(tempfile.mkdtemp(prefix="pytest-waves-"))

    def remove(self) -> None:
        """Remove the directory and everything written to it.

        The controller does this when pytest cleans up the configuration,
        which in a normal run is after the workers have exited.
        """
        shutil.rmtree(self.directory, ignore_errors=True)

    def write_classification(self, worker: int, classification: Classification) -> None:
        """Put the classification that ``worker`` made into the channel."""
        value = {
            "waves": classification.waves,
            "continue_on_failure": sorted(classification.continue_on_failure),
            "groups": classification.groups,
        }
        self._write(self._classification(worker), value)

    def write_configuration_error(self, worker: int, message: str) -> None:
        """Put the configuration error that ``worker`` found into the channel, in place of a classification."""
        self._write(self._classification(worker), {"error": message})

    def read_classification(self, worker: int) -> Classification | None:
        """Give the result of the collection of ``worker``, as ``classify`` produced it there.

        That is the worker's classification, or None if the worker wrote
        nothing, as in a run that pytest-waves leaves alone.  If the worker
        found a configuration error, this raises it as ``pytest.UsageError``.
        """
        try:
            text = self._classification(worker).read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        value = json.loads(text)
        if "error" in value:
            raise pytest.UsageError(value["error"])
        groups = {nodeid: Group(*group) for nodeid, group in value["groups"].items()}
        return Classification(tuple(value["waves"]), frozenset(value["continue_on_failure"]), groups)

    def _classification(self, worker: int) -> Path:
        """The file of the worker.  Its number tells it apart from the files of the other workers."""
        return self.directory / f"classification-{worker}.json"

    @staticmethod
    def _write(file: Path, value: object) -> None:
        """Write a file of the channel, once.

        It is written under another name and then renamed, so that under its
        own name it is either complete or absent.
        """
        unfinished = file.with_name(file.name + ".tmp")
        unfinished.write_text(json.dumps(value), encoding="utf-8")
        os.replace(unfinished, file)
