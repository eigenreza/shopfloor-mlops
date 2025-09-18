#!/usr/bin/env bash
# Deploys the current folder straight to the target workspace.
set -e
databricks bundle deploy -t "$1"
