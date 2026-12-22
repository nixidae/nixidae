# Update a hash

A `fetchurl`, a `fetchFromGitHub` or a vendored dependency has a hash. When you
change the version, the hash is wrong, and you copy the new one from an error
message. `--update-fod` does that for you.

1. Change the version, and leave the old hash. For a new fetch, write
   a wrong one: `sha256-` with 43 times `A` and a `=`.
2. Look at what would change:

   ```console
   $ pynix build --file ./package.nix --update-fod --dry-run
   ```

3. Write it:

   ```console
   $ pynix build --file ./package.nix --update-fod
   ```

pynix builds, reads each hash that does not fit, and replaces it in your file. It
prints the change as a diff on standard error:

```diff
-  hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
+  hash = "sha256-WpqZbcKSzCTc9BHO6H6S9qrluNE72caBm0x6nc4IGKs=";
```

The result says how many it changed, in `updatedFods`.

The hash must be a plain string in a file that you can write. pynix does not change
a hash that Nix code computes, such as `lib.fakeHash`, or one in another repository.

A new hash means that you trust what the server sent now. Read the diff before you
commit it.
