# Read what an edit changes

This page follows one edit through the built-in NixOS configuration, from the
option to the derivations.

## Make the edit

`a` opens the dialog. It shows the type, the description and the present value
of the option while you type its path.

![The dialog of a new edit, with the option services.openssh.enable and the value true](pictures/edit.svg)

The value is a Nix expression. `lib`, `config` and the module arguments, such as
`pkgs` on NixOS, are in scope. `lib.mkForce true` works.

## Read the cascade

The pane on the left is the cascade: each option whose value the edit changed.
One `true` changed 30 options here.

![The cascade after the edit, with networking.firewall.allowedTCPPorts selected](pictures/cascade.svg)

`✎` marks the option that the edit sets. The numbers after an option count its
changes: `~27 +2` is 27 changed values and two new ones. `enter` opens the row
and lists them.

The pane on the right describes the selected option. Here it answers why port 22
is open:

- **Definitions** lists the modules that set the option. The green line with `+`
  is new: `sshd.nix` now adds `[ 22 ]`.
- **Value** is the difference between the value before and the value after.

Modules that define the option and that the edit left alone fold after three. `D`
shows all of them.

## Read why a derivation builds again

The last row of the cascade holds the derivations. Open it and select one.

![The derivation etc, with the inputs that changed and the attributes that differ](pictures/derivation.svg)

- **Inputs that changed** lists the derivations that this one builds on and that
  are not the same any more. Under the row on the left, `enter` on an input goes
  to the row of that input. Follow the inputs to the first cause.
- **Attributes that changed** compares the two `.drv` files.

A derivation that comes with its own inputs, such as a package with its sources,
shows as one row with `+N inputs`.

modiff lists what Nix must build. It does not look in a binary cache, so some of
these may be downloads.

## When an edit fails

An edit that does not evaluate shows a red `!` under the option that the error
names. If the error names none, it shows under the option that the edit sets. The
pane on the right says where the evaluation met the error first. This is often
`assertions`, which reads nearly every option.

`e` opens the edit again and `x` deletes it. `space` turns it off, once `tab` has
moved to the list of edits: in the cascade, `space` opens and closes a row.
