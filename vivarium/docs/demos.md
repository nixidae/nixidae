# Demos

The recording is a real terminal session. Start it to see it, or go to the guide to do the
same.

## Correct a failed check against a live guest

```{recording} recordings/debug.cast
:poster: 53

The check asks for port 80 and fails, and the run waits with the guest still up. `exec`
shows that nginx listens on port 8080. The corrected check passes against the same guest.
```

Guide: [Debug a run](guides/debug-a-run.md).
