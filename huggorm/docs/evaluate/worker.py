import anyio

import huggorm


async def total_size(store: huggorm.AsyncStore, path: huggorm.StorePath) -> int:
    info = await store.query_path_info(path)
    return info.nar_size()


async def main() -> None:
    async with huggorm.worker() as session:
        store = await session.store("dummy://?read-only=false")
        path = await store.add_to_store("hello", b"hello\n")
        print(await total_size(store, path))
        state = await session.eval(store)
        value = await state.eval_expr("1 + 1")
        print(await value.integer())


anyio.run(main)
