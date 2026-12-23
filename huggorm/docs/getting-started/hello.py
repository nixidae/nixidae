import huggorm

store = huggorm.Store("dummy://?read-only=false")
path = store.add_to_store("hello", b"hello\n")
print(store.print_store_path(path))
