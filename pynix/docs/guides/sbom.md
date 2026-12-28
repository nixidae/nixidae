# Make a software bill of materials

An SBOM lists what a package contains. Some customers and laws ask for one, and a
scanner uses it to find known vulnerabilities.

```console
$ pynix sbom --file '<nixpkgs>' --attr hello > hello.cdx.json
```

The command builds the package, and lists each package that it needs when it runs:
the name, the version, the license, the source, the hashes and the patches.

```console
$ jq -r '.components[] | [.name, .version, .licenses[0].license.id] | @tsv' hello.cdx.json
glibc	2.44	LGPL-2.0-or-later
libidn2	2.3.8	LGPL-3.0-or-later
libunistring	1.4.2	LGPL-3.0-or-later
xgcc	16.2.0	GPL-3.0-or-later
```

- The format is CycloneDX 1.7. `--format spdx` gives SPDX 2.3.
- `--buildtime` adds the compilers, the build tools and the sources.
- `--cpe-dictionary FILE` helps a scanner that searches by CPE name. The file is a
  CSV of names, such as the one in
  [tiiuae/cpedict](https://github.com/tiiuae/cpedict).

The file also names what is inside each package: the Go modules and Rust crates in a
program, and the Python, npm, Composer and RubyGems packages in its files. They are in
the `components` of that package.

Two cases lack them, with no warning:

- Go modules and Rust crates in a macOS program (nixidae/nixidae#2355). A Linux program
  has them, on any machine.
- An SPDX file, for every kind (nixidae/nixidae#2358). Use CycloneDX to find
  vulnerabilities in them.

An SPDX file holds the time it was made. Set `SOURCE_DATE_EPOCH` to get the same file
each time.
