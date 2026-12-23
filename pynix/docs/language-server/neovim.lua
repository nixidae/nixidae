vim.lsp.config("pynix", {
  cmd = { "pynix-lsp" },
  filetypes = { "nix" },
  root_markers = { "flake.nix", "default.nix", ".git" },
})
vim.lsp.enable("pynix")
