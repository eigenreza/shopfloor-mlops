#!/usr/bin/env bash
# Downloads the public datasets (about 3.4 GB) into data/raw/. Resumes interrupted downloads.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p data/raw/metropt2 data/raw/visa
curl -fL -C - --retry 5 -o data/raw/metropt2/MetroPT2.csv "https://zenodo.org/api/records/7766691/files/MetroPT2.csv/content"
curl -fL -C - --retry 5 -o data/raw/visa/VisA_20220922.tar "https://amazon-visual-anomaly.s3.us-west-2.amazonaws.com/VisA_20220922.tar"
mkdir -p data/raw/visa/extracted
tar -xf data/raw/visa/VisA_20220922.tar -C data/raw/visa/extracted pcb1 capsules cashew split_csv
