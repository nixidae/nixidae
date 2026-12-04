/*
  The providers' starting configuration, as RouterOS commands: addresses,
  BGP sessions and routing policy. The course's BGP assignments are the
  customer's side; these routers come configured, as a real provider's
  do.

  - transit (AS 64500) is "the internet": it originates
    198.51.100.0/24 and 203.0.113.0/24 and sends every route it has to
    isp1 and isp2.
  - isp1 (AS 64501) is a careful provider. It takes only the
    company's registered prefix, tags every route it sends, and acts on
    the communities it publishes (course/assignments/12-communities.md).
  - isp2 (AS 64502) is a careless one: it takes whatever its customer
    sends. Assignment 13 mends it.

  Each provider gives its customer, its peer and its transit the local
  preference real providers do: a customer's route first (200), a peer's
  next (150), transit last (100). It sends its peer and its transit only
  its own networks and its customers' routes.
*/
{ lib, topology }:
let
  inherit (topology) devices company;

  # Every cable end of `device`, with the device and address at the
  # other end.
  ends =
    device:
    lib.concatLists (
      lib.mapAttrsToList (
        _: cable:
        lib.optional (cable.a.device == device) {
          self = cable.a;
          other = cable.b;
        }
        ++ lib.optional (cable.b.device == device) {
          self = cable.b;
          other = cable.a;
        }
      ) (lib.filterAttrs (_: cable: cable.a ? address) topology.cables)
    );

  bare = address: lib.head (lib.splitString "/" address);
  network =
    address:
    let
      octets = lib.splitString "." (bare address);
    in
    "${lib.concatStringsSep "." (lib.take 3 octets)}.0/${lib.last (lib.splitString "/" address)}";
  asOf = device: if device == "edge" then company.as else devices.${device}.as;

  # Addresses, the networks it announces, and one BGP session per
  # cable. A session's port names it, and its filter chains are
  # `<port>-in` and `<port>-out`, so `chains` decides each session's
  # policy.
  base = name: chains: ''
    /interface bridge add name=networks comment="the provider's own networks"
    ${lib.concatMapStrings (address: ''
      /ip address add address=${address} interface=networks
      /ip firewall address-list add list=own address=${network address}
    '') devices.${name}.networks}
    ${lib.concatMapStrings (end: ''
      /ip address add address=${end.self.address} interface=${end.self.port}
    '') (ends name)}
    /routing bgp instance add name=${name} as=${toString devices.${name}.as} router-id=${
      bare (lib.head devices.${name}.networks)
    }
    ${lib.concatMapStrings (
      end:
      let
        port = end.self.port;
      in
      ''
        /routing bgp connection add name=${port} instance=${name} local.role=ebgp remote.address=${bare end.other.address} remote.as=${toString (asOf end.other.device)} hold-time=9s keepalive-time=3s input.filter=${chains.${port}.input} output.filter-chain=${chains.${port}.output} output.network=own${chains.${port}.extra or ""}
      ''
    ) (ends name)}
  '';

  # isp1's policy. Its communities, as course/assignments/12-communities.md
  # publishes them:
  #   64501:80, 64501:120   set the local preference of the customer's route
  #   64501:1 to 64501:3    prepend 64501 that many times toward peer and transit
  #                         (measured: `set bgp-path-prepend N` leaves the AS
  #                         N times on the path, so each rule sets one more)
  #   64501:666             blackhole this /32 inside the customer's prefix
  #   64501:1000, :2000, :3000  isp1 tags each route it sends: from a
  #                         customer, from its peer, from transit
  isp1 = ''
    /routing filter rule
    add chain=customer-in rule="if (dst in ${company.prefix} && dst-len == 24) { jump customer-accept }"
    add chain=customer-in rule="if (dst in ${company.prefix} && dst-len == 32 && bgp-communities includes 64501:666) { set blackhole yes; append bgp-communities no-export; accept }"
    add chain=customer-in rule="reject"
    add chain=customer-accept rule="set bgp-local-pref 200; append bgp-communities 64501:1000"
    add chain=customer-accept rule="if (bgp-communities includes 64501:80) { set bgp-local-pref 80 }"
    add chain=customer-accept rule="if (bgp-communities includes 64501:120) { set bgp-local-pref 120 }"
    add chain=customer-accept rule="accept"
    add chain=peer-in rule="set bgp-local-pref 150; append bgp-communities 64501:2000; accept"
    add chain=transit-in rule="set bgp-local-pref 100; append bgp-communities 64501:3000; accept"
    add chain=own-tag rule="if (dst in 198.18.1.0/24) { append bgp-communities 64501:1000 }"
    add chain=upstream-out rule="jump own-tag"
    add chain=upstream-out rule="if (bgp-communities includes 64501:1) { set bgp-path-prepend 2 }"
    add chain=upstream-out rule="if (bgp-communities includes 64501:2) { set bgp-path-prepend 3 }"
    add chain=upstream-out rule="if (bgp-communities includes 64501:3) { set bgp-path-prepend 4 }"
    add chain=upstream-out rule="if (bgp-communities includes 64501:1000) { accept }"
    add chain=upstream-out rule="reject"
    add chain=customer-out rule="jump own-tag"
    add chain=customer-out rule="accept"
  '';

  isp2 = ''
    /routing filter rule
    add chain=customer-in rule="set bgp-local-pref 200; append bgp-communities 64502:1000; accept"
    add chain=peer-in rule="set bgp-local-pref 150; accept"
    add chain=transit-in rule="set bgp-local-pref 100; accept"
    add chain=upstream-out rule="if (bgp-communities includes 64502:1000 || dst in 198.18.2.0/24) { accept }"
    add chain=upstream-out rule="reject"
    add chain=customer-out rule="accept"
  '';

  transit = ''
    /routing filter rule
    add chain=customer-in rule="accept"
    add chain=customer-out rule="accept"
  '';

  isp = {
    customer = {
      input = "customer-in";
      output = "customer-out";
      extra = " output.default-originate=always";
    };
    peer = {
      input = "peer-in";
      output = "upstream-out";
    };
    transit = {
      input = "transit-in";
      output = "upstream-out";
    };
  };
  customers = {
    input = "customer-in";
    output = "customer-out";
  };
in
{
  # The policy goes first, so each session starts with its filters.
  isp1 = isp1 + base "isp1" isp;
  isp2 = isp2 + base "isp2" isp;
  transit =
    transit
    + base "transit" {
      isp1 = customers;
      isp2 = customers;
    };
}
