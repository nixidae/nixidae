from vivarium_k8s import bring_up
from vivarium_runner import Machines


async def test(vms: Machines) -> None:
    await bring_up(vms)
