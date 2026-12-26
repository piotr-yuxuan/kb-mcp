#!/bin/zsh -l
# Opened from Finder: evaluate the search, then keep this window open until a key.
python3 "${0:A:h}/evaluate.py" "$@"
code=$?
print -n "Press a key to close this window. "
read -sk 1
exit $code
