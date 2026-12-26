from vivarium_runner import Machines


async def test(vms: Machines) -> None:
    await vms.server.succeed("curl --fail --silent localhost:80")
