import json

import huggorm

store = huggorm.Store("dummy://?read-only=false")
state = huggorm.EvalState(store)

# The set is evaluated. What is in it is not, until you force it.
config = state.eval_expr("""
  {
    name = "web";
    ports = [ 80 443 ];
    broken = throw "nobody reads this";
  }
""")
print(config.type_name(), config.names())

# Walk to an attribute, force it, and read it.
ports = config.get("ports")
state.force(ports)
print(ports.length(), ports.at(1).integer())

# Or take a whole value as data. This forces all of it.
print(json.loads(ports.to_json()))

# Call a function.
greet = state.eval_expr('name: "hello ${name}"')
print(greet(state.make_string("Nix")).string_value())

# Call one that takes an attribute set, with its defaults.
service = state.eval_expr("{ name, port ? 8080 }: { inherit name port; }")
print(service.apply_auto(state.eval_expr('{ name = "web"; }')).to_json())

# An error is an exception.
try:
    state.force(config.get("broken"))
except huggorm.errors.ThrownError as error:
    print(error)
