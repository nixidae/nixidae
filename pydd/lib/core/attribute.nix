# The attribute of `pkgs` that a project names in its own file, as `"libffi.dev"`.
{ lib, pkgs }:
/**
  The package at *name*, whose dots walk into `pkgs`. *where* opens the message for a name that nixpkgs does not
  hold: the table of the project and the package it speaks of.
*/
where: name:
let
  parts = lib.splitString "." name;
in
if lib.hasAttrByPath parts pkgs then
  lib.getAttrFromPath parts pkgs
else
  throw "${where} the name '${name}', and nixpkgs holds no attribute of that name."
