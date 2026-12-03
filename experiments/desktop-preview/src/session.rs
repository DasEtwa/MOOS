//! Presentation-independent preview state. No system actions or authentication.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Screen {
    Boot,
    Login,
    Desktop,
    Stopped,
}

pub const DEMO_CODE: &str = "moos";
const BOOT_MS: u64 = 950;

pub struct Session {
    pub screen: Screen,
    boot_started_ms: u64,
}

impl Session {
    pub fn new() -> Self {
        Self {
            screen: Screen::Boot,
            boot_started_ms: 0,
        }
    }

    pub fn tick(&mut self, now_ms: u64) -> bool {
        if self.screen == Screen::Boot && now_ms.saturating_sub(self.boot_started_ms) >= BOOT_MS {
            self.screen = Screen::Login;
            true
        } else {
            false
        }
    }

    pub fn restart(&mut self, now_ms: u64) {
        self.boot_started_ms = now_ms;
        self.screen = Screen::Boot;
    }

    pub fn stop(&mut self) {
        self.screen = Screen::Stopped;
    }

    pub fn sign_out(&mut self) {
        self.screen = Screen::Login;
    }

    pub fn submit_demo_code(&mut self, code: &str) -> bool {
        if self.screen != Screen::Login || code != DEMO_CODE {
            return false;
        }
        self.screen = Screen::Desktop;
        true
    }
}
