#!/bin/sh -l

time=$(date)
echo "::set-output name=time::$time"
pytest $1
