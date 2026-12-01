// The Poké Ball icon of the built program (Explorer, taskbar), from build\claude_pokemon.ico.
fn main() {
    println!("cargo:rerun-if-changed=../build/claude_pokemon.ico");
    let mut res = winresource::WindowsResource::new();
    res.set_icon("../build/claude_pokemon.ico");
    if let Err(e) = res.compile() {
        println!("cargo:warning=no icon in the exe: {e}");
    }
}
