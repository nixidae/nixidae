/*
  The uplink's addresses: what the relay and the router give a guest on
  `vec0`.

  Not the host's own address, netmask and router: the host's LAN is then
  on-link to the guest, and a test depends on where the host is. QEMU's user-mode network has used
  10.0.2.0/24 for years, so a reader knows it.

  The one place they are written. modules/router.nix reads them, and
  `machineSpec` in lib.nix hands them to the runner as `uplinkNetwork`.
*/
rec {
  net = "10.0.2";
  prefixLength = 24;
  subnet = "${net}.0/${toString prefixLength}";
  gateway = "${net}.2";
  dns = "${net}.3";
  # Of the default route on `vec0`, leased or static. Above 1024, networkd's
  # for a lease and the kernel's for an IPv6 route with none: every default
  # route a segment gives wins, as the uplink is management.
  metric = 2048;
  # The router's own address for services the guests reach: the router
  # sends a guest's TCP to `gateway` on to the host, as QEMU's user
  # network does.
  services = "${net}.4";
  # The router's own programs, as a guest of its own uplink
  # (`vivarium.router.egress`).
  egress = "${net}.5";
  # A routed guest's host part, by its `vivarium.index`; every other guest
  # takes index 0's.
  host = index: 15 + index;
  address = index: "${net}.${toString (host index)}";

  # A ULA prefix: the egress makes every connection, so the guests'
  # addresses never leave the run. glibc prefers IPv4 to a ULA source.
  prefix6 = "fd00:10:0:2::";
  gateway6 = "${prefix6}2";
  address6 = index: "${prefix6}${toString (host index)}";

  /**
    What the runner reads: `UplinkNetworkJson` in vivarium_runner/forward.py.
  */
  spec = {
    address = address 0;
    inherit
      prefixLength
      gateway
      dns
      gateway6
      ;
  };
}
