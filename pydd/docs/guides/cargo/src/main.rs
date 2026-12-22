fn main() {
    println!("{}", next("1.2.3"));
}

fn next(version: &str) -> semver::Version {
    let mut version = semver::Version::parse(version).unwrap();
    version.minor += 1;
    version.patch = 0;
    version
}

#[test]
fn the_minor_goes_up() {
    assert_eq!(next("1.2.3").to_string(), "1.3.0");
}
