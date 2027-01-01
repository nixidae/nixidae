# slow-boot's check on a guest whose init is dinit, with its own kernel
# under libkrun (docs/design/dinix-guests.md).
{ vivarium, ... }@args:
import ../slow-boot (
  args
  // {
    name = "slow-boot-dinix";
    backend = "krun";
    unit = "hangs";
    guest = hangs: {
      imports = [ vivarium.kinds.dinix ];
      vivarium.dinix.modules = [
        {
          services.hangs = {
            type = "scripted";
            command = hangs;
            dinix.critical = false;
          };
        }
      ];
    };
  }
)
