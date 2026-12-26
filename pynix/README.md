# pynix

[![Documentation](https://img.shields.io/badge/docs-nixidae.org-blue)](https://nixidae.org/pynix/)

`pynix`, a Nix CLI in Python, with its command-line layer (`libpynix`) and its
language server (`pynix-lsp`). They run Nix through
[huggorm](https://github.com/nixidae/huggorm)'s bindings.

[pynix-review](https://nixidae.org/pynix-review/), in the same repository, shows what a
nixpkgs change rebuilds.

    pynix build --file . --attr hello
    pynix eval --expr '1 + 1'

[Documentation](https://nixidae.org/pynix/)

---

*This project is made possible by*

[![Dynamist](.assets/dynamist-logo.png)](https://dynamist.se/)
