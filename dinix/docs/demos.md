# Demos

The recording is a real terminal session. Start it to see it, or go to the guide to do the
same.

## Start and stop services in a terminal interface

```{recording} recordings/services.cast
:poster: 19

The key `l` shows the log of `database`, and `x` stops it. `migrate` depends on it and
stops too, but `worker` goes on. The key `s` on `migrate` starts `database` first.
```

Guide: [Change a service while the others run](user.md#change-a-service-while-the-others-run).
