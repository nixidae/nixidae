import anyio

import huggorm


async def main() -> None:
    async with huggorm.AsyncSession() as session:
        state = session.eval(session.store("dummy://"))
        total = await state.eval_expr("builtins.foldl' builtins.add 0 [ 1 2 3 ]")
        print(await total.integer())


anyio.run(main)
