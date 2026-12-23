from vivarium_runner import Machines


async def test(vms: Machines) -> None:
    await vms.machine.succeed("hello")
