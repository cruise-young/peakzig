# -*- coding: utf-8 -*-
"""Shared cancellation signal for analysis task execution."""


class TaskCancellationRequested(Exception):
    """Raised when an in-flight analysis task should stop cooperatively."""

