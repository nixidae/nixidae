#!nix
{ grains, ... }:
{
  greeting."test.succeed_without_changes" = [
    { name = "hello from ${grains.kernel}"; }
  ];
}
