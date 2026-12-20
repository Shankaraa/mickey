#! /bin/bash

# The AppImage's start script (python-appimage fills in the interpreter): the same as running `mickey`.
{{ python-executable }} -m mickey "$@"
