use std::net::TcpListener;
use std::thread;
use std::time::Duration;

fn main() -> std::io::Result<()> {
    let listener = TcpListener::bind("127.0.0.1:0")?;
    std::fs::write("demo.pid", std::process::id().to_string())?;
    loop {
        if let Ok((_stream, _addr)) = listener.accept() {
            // handle the connection
        }
        thread::sleep(Duration::from_millis(50));
    }
}
