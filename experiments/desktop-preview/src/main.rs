mod session;
mod theme;

use oxide_gui::prelude::*;
use session::{DEMO_CODE, Screen, Session};
use std::io;
use std::path::PathBuf;
use theme::Assets;

const INITIAL: Size = Size::new(900, 560);
const BAR_HEIGHT: i32 = 40;
const BAR_CONTROL: u32 = 30;
const POWER_ACTIONS: [(&str, &str); 3] = [
    ("sign_out", "Abmelden"),
    ("restart", "Neustart"),
    ("stop", "Herunterfahren"),
];

#[derive(Clone, Copy)]
enum DemoNetwork {
    Wifi,
    Ethernet,
}

struct Preview {
    network: DemoNetwork,
    session: Session,
    assets: Assets,
    focus: FocusManager,
    password: PasswordInput,
    arrow: IconButton,
    power: IconButton,
    settings: IconButton,
    search_button: IconButton,
    search_input: TextInput,
    search_open: bool,
    files: IconButton,
    desktop_settings: IconButton,
    desktop_power: IconButton,
    power_open: bool,
    power_options: [Button; 3],
    wake: Button,
    modal: ModalDialog,
    wrong_code: bool,
    reduced_motion: bool,
    now_ms: u64,
    rendered: Option<Screen>,
    smoke: bool,
}

impl Preview {
    fn new(assets: Assets, smoke: bool) -> Self {
        let mut password = PasswordInput::new("Login");
        password.show_reveal_button = false;
        password.mask_char = '*';
        let arrow = IconButton::new(assets.arrow.clone())
            .with_variant(ButtonVariant::Ghost)
            .with_icon_size(23);
        let power = IconButton::new(assets.power.clone()).with_icon_size(22);
        let settings = IconButton::new(assets.settings.clone()).with_icon_size(22);
        Self {
            session: Session::new(),
            network: DemoNetwork::Wifi,
            search_button: task_icon(&assets.search),
            search_input: TextInput::new("Apps suchen"),
            search_open: false,
            files: task_icon(&assets.folder),
            desktop_settings: task_icon(&assets.settings),
            desktop_power: task_icon(&assets.power),
            power_open: false,
            power_options: POWER_ACTIONS
                .map(|(_, label)| Button::new(label).with_variant(ButtonVariant::Ghost)),
            assets,
            focus: FocusManager::new(),
            password,
            arrow,
            power,
            settings,
            wake: Button::new("Demo neu starten"),
            modal: ModalDialog::new(),
            wrong_code: false,
            reduced_motion: false,
            now_ms: 0,
            rendered: None,
            smoke,
        }
    }

    fn set_focus_for_screen(&mut self) {
        let order = match self.session.screen {
            Screen::Login => vec![
                self.password.id(),
                self.arrow.id(),
                self.power.id(),
                self.settings.id(),
            ],
            Screen::Desktop if self.power_open => {
                self.power_options.iter().map(Widget::id).collect()
            }
            Screen::Desktop => {
                let mut order = vec![self.search_button.id()];
                if self.search_open {
                    order.push(self.search_input.id());
                }
                order.extend([
                    self.files.id(),
                    self.desktop_settings.id(),
                    self.desktop_power.id(),
                ]);
                order
            }
            Screen::Stopped => vec![self.wake.id()],
            Screen::Boot => vec![],
        };
        self.focus.set_focus(order.first().copied());
        self.focus.set_focus_order(order);
    }

    fn layout(&mut self, size: Size) {
        let x = size.width as i32 / 2;
        let y = size.height as i32 / 2;
        self.password
            .set_bounds(Rect::new(x - 148, y + 18, 256, 40));
        self.arrow.set_bounds(Rect::new(x + 108, y + 20, 38, 36));
        self.power.set_bounds(Rect::new(x - 52, y + 108, 40, 40));
        self.settings.set_bounds(Rect::new(x + 12, y + 108, 40, 40));
        let bar_y = size.height as i32 - BAR_HEIGHT + 5;
        let search_width = if self.search_open { 200 } else { 40 };
        let search_x = x - search_width / 2;
        self.search_button
            .set_bounds(Rect::new(search_x, bar_y, 40, BAR_CONTROL));
        self.search_input
            .set_bounds(Rect::new(search_x + 40, bar_y, 160, BAR_CONTROL));
        self.files
            .set_bounds(Rect::new(search_x - 42, bar_y, 34, BAR_CONTROL));
        self.desktop_settings.set_bounds(Rect::new(
            search_x + search_width + 8,
            bar_y,
            34,
            BAR_CONTROL,
        ));
        self.desktop_power
            .set_bounds(Rect::new(10, bar_y, 36, BAR_CONTROL));
        let menu = Self::power_menu_bounds(size);
        for (index, button) in self.power_options.iter_mut().enumerate() {
            button.set_bounds(Rect::new(
                menu.x + 5,
                menu.y + 5 + index as i32 * 33,
                menu.width - 10,
                32,
            ));
        }
        self.wake.set_bounds(Rect::new(x - 82, y + 30, 164, 37));
    }

    fn power_menu_bounds(size: Size) -> Rect {
        Rect::new(10, size.height as i32 - BAR_HEIGHT - 116, 164, 108)
    }

    fn set_power_menu(&mut self, open: bool) {
        self.power_open = open;
        self.set_focus_for_screen();
        if !open {
            self.focus.set_focus(Some(self.desktop_power.id()));
        }
    }

    fn set_search(&mut self, open: bool) {
        self.search_open = open;
        self.search_input.set_text("");
        self.set_focus_for_screen();
        if open {
            self.focus.set_focus(Some(self.search_input.id()));
        }
    }

    fn search_results(&self) -> impl Iterator<Item = &'static str> {
        let query = self.search_input.text.trim().to_lowercase();
        ["Dateien", "Einstellungen"]
            .into_iter()
            .filter(move |name| name.to_lowercase().contains(&query))
    }

    fn launch(&mut self, name: &'static str) {
        self.set_search(false);
        self.modal.show(
            name,
            "Diese App ist in der Vorschau noch nicht angebunden.",
            vec![option("cancel", "Schliessen")],
        );
    }

    fn submit(&mut self) {
        self.wrong_code = !self.session.submit_demo_code(self.password.text());
        self.password.set_text("");
        self.set_focus_for_screen();
    }

    fn restart(&mut self) {
        self.password.set_text("");
        self.wrong_code = false;
        self.session.restart(self.now_ms);
        self.set_focus_for_screen();
    }

    fn dialog_result(&mut self, result: &str) {
        match result {
            "sign_out" => self.session.sign_out(),
            "restart" => self.restart(),
            "stop" => {
                self.password.set_text("");
                self.wrong_code = false;
                self.session.stop();
            }
            "motion" => self.reduced_motion = !self.reduced_motion,
            _ => {}
        }
        self.set_focus_for_screen();
    }
}

fn centered(
    r: &mut Renderer<'_>,
    x: i32,
    y: i32,
    width: u32,
    text: &str,
    font: FontStyle,
    color: Color,
) {
    r.draw_text_in_rect(
        Rect::new(x - width as i32 / 2, y, width, 26),
        text,
        TextAlign::Center,
        VerticalAlign::Center,
        font,
        color,
    );
}

fn task_icon(image: &Image) -> IconButton {
    IconButton::new(image.clone())
        .with_variant(ButtonVariant::Ghost)
        .with_icon_size(23)
}

fn inset_field(t: &Theme) -> Theme {
    let mut field = t.clone();
    field.border = Color::TRANSPARENT;
    field.border_strong = Color::TRANSPARENT;
    field.border_focused = Color::TRANSPARENT;
    field.input_bg = Color::TRANSPARENT;
    field
}

fn option(id: &str, label: &str) -> ModalButton {
    ModalButton::new(id, label, ButtonVariant::Secondary)
}

impl AppHandler for Preview {
    fn on_event(&mut self, event: &Event, control: &mut AppControl<'_>) {
        match *event {
            Event::CloseRequested => {
                control.request_exit();
                return;
            }
            Event::Resize { .. } => {
                control.request_redraw();
                return;
            }
            Event::Tick { elapsed_ms } => {
                let animate = self.session.screen == Screen::Boot
                    && !self.reduced_motion
                    && elapsed_ms / 180 != self.now_ms / 180;
                self.now_ms = elapsed_ms;
                if self.rendered == Some(Screen::Boot) && self.session.tick(elapsed_ms) {
                    self.set_focus_for_screen();
                    control.request_redraw();
                } else if animate {
                    let size = control.window_size();
                    control.request_redraw_rect(Rect::new(
                        size.width as i32 / 2 - 30,
                        size.height as i32 / 2 + 19,
                        60,
                        16,
                    ));
                }
                if self.smoke {
                    match self.rendered {
                        Some(Screen::Login) if self.session.screen == Screen::Login => {
                            self.password.set_text(DEMO_CODE);
                            self.submit();
                            control.request_redraw();
                        }
                        Some(Screen::Desktop) => control.request_exit(),
                        _ => {}
                    }
                    if elapsed_ms >= 5000 && self.rendered != Some(Screen::Desktop) {
                        control.request_exit();
                    }
                }
                return;
            }
            _ => {}
        }

        let size = control.window_size();
        self.layout(size);
        let mut ctx = WidgetContext::new(&self.assets.palette, &mut self.focus);
        let outcome = if self.modal.open {
            let outcome = self.modal.handle_event(event, &mut ctx, size);
            if let Some(result) = self.modal.take_result() {
                self.dialog_result(&result);
            }
            outcome
        } else if let Event::KeyDown {
            key: KeyCode::Tab,
            modifiers,
            ..
        } = *event
        {
            if modifiers.shift {
                self.focus.focus_prev();
            } else {
                self.focus.focus_next();
            }
            EventOutcome::CONSUMED
        } else {
            let mut outcome = EventOutcome::IGNORED;
            match self.session.screen {
                Screen::Desktop if self.power_open => {
                    let close = matches!(
                        event,
                        Event::KeyDown {
                            key: KeyCode::Escape,
                            ..
                        }
                    ) || matches!(*event, Event::MouseDown { pos, .. }
                            if !Self::power_menu_bounds(size).contains_point(pos));
                    if close {
                        self.set_power_menu(false);
                        outcome.merge(EventOutcome::CONSUMED);
                    } else {
                        for (button, (action, _)) in
                            self.power_options.iter_mut().zip(POWER_ACTIONS)
                        {
                            outcome.merge(button.handle_event(event, &mut ctx));
                            if button.take_clicked() {
                                self.power_open = false;
                                self.dialog_result(action);
                                outcome.merge(EventOutcome::CONSUMED);
                                break;
                            }
                        }
                    }
                }
                Screen::Boot => {}
                Screen::Login => {
                    // Deliberately omit a clipboard provider for the demo-code field.
                    outcome.merge(self.password.handle_event(event, &mut ctx));
                    outcome.merge(self.arrow.handle_event(event, &mut ctx));
                    outcome.merge(self.power.handle_event(event, &mut ctx));
                    outcome.merge(self.settings.handle_event(event, &mut ctx));
                    let submitted = self.password.take_submitted();
                    let arrow = self.arrow.take_clicked();
                    if submitted || arrow {
                        self.submit();
                    } else if self.power.take_clicked() {
                        self.modal.show(
                            "Power",
                            "Nur die Demo wird beeinflusst.",
                            vec![
                                option("cancel", "Abbrechen"),
                                option("restart", "Neustart"),
                                option("stop", "Ausschalten"),
                            ],
                        );
                    } else if self.settings.take_clicked() {
                        let description = if self.reduced_motion {
                            "Bewegung ist reduziert."
                        } else {
                            "Animationen sind an."
                        };
                        self.modal.show(
                            "Einstellungen",
                            description,
                            vec![
                                option("cancel", "Schliessen"),
                                option("motion", "Umschalten"),
                            ],
                        );
                    }
                }
                Screen::Desktop => {
                    outcome.merge(self.search_button.handle_event(event, &mut ctx));
                    outcome.merge(self.files.handle_event(event, &mut ctx));
                    outcome.merge(self.desktop_settings.handle_event(event, &mut ctx));
                    outcome.merge(self.desktop_power.handle_event(event, &mut ctx));
                    if self.search_open {
                        outcome.merge(self.search_input.handle_event(event, &mut ctx));
                    }
                    if self.search_button.take_clicked()
                        || (self.search_open
                            && matches!(
                                event,
                                Event::KeyDown {
                                    key: KeyCode::Escape,
                                    ..
                                }
                            ))
                    {
                        self.set_search(!self.search_open);
                        outcome.merge(EventOutcome::CONSUMED);
                    } else if self.files.take_clicked() {
                        self.launch("Dateien");
                    } else if self.desktop_settings.take_clicked() {
                        self.launch("Einstellungen");
                    } else if self.desktop_power.take_clicked() {
                        self.set_search(false);
                        self.set_power_menu(true);
                    } else if self.search_open && self.search_input.take_submitted() {
                        let name = self.search_results().next();
                        if let Some(name) = name {
                            self.launch(name);
                        }
                    }
                }
                Screen::Stopped => {
                    outcome.merge(self.wake.handle_event(event, &mut ctx));
                    if self.wake.take_clicked() {
                        self.restart();
                    }
                }
            }
            outcome
        };
        if let Some(cursor) = outcome.cursor {
            control.set_cursor(cursor);
        } else if matches!(event, Event::MouseMove { .. }) {
            control.set_cursor(CursorIcon::Default);
        }
        if outcome.redraw {
            control.request_redraw();
        }
    }

    fn on_render(&mut self, r: &mut Renderer<'_>, control: &mut AppControl<'_>) {
        let size = control.window_size();
        self.layout(size);
        let x = size.width as i32 / 2;
        let y = size.height as i32 / 2;
        let t = &self.assets.palette;
        r.fill_rect(Rect::new(0, 0, size.width, size.height), t.background);

        match self.session.screen {
            Screen::Boot | Screen::Login => {
                r.draw_image(
                    &self.assets.logo,
                    Rect::new(x - 48, y - 150, 96, 96),
                    ScaleMode::Bilinear,
                );
                if self.session.screen == Screen::Boot {
                    centered(
                        r,
                        x,
                        y - 43,
                        320,
                        "MOOS wird vorbereitet",
                        t.font_bold(),
                        t.text_primary,
                    );
                    centered(
                        r,
                        x,
                        y - 15,
                        320,
                        "Lokales Theme bereit",
                        t.font_small(),
                        t.text_secondary,
                    );
                    for i in 0..3 {
                        let active = self.reduced_motion || i == (self.now_ms / 180 % 3) as i32;
                        r.fill_circle(
                            (x + 14 * (i - 1)) as f32,
                            (y + 27) as f32,
                            3.0,
                            if active { t.accent } else { t.border },
                        );
                    }
                } else {
                    centered(
                        r,
                        x,
                        y - 36,
                        320,
                        "Personal",
                        t.font_heading(),
                        t.text_primary,
                    );
                    let focused = self.focus.is_focused(self.password.id());
                    r.fill_rounded_rect(
                        Rect::new(x - 148, y + 18, 296, 40),
                        9.0,
                        if focused { t.surface_hover } else { t.surface },
                    );
                    self.password.render(r, &inset_field(t), focused);
                    self.arrow
                        .render(r, t, self.focus.is_focused(self.arrow.id()));
                    let hint = if self.wrong_code {
                        "Falscher Demo-Code. Verwende moos."
                    } else {
                        "Demo-Code: moos  |  Kein echtes Passwort eingeben"
                    };
                    centered(r, x, y + 66, 420, hint, t.font_small(), t.text_secondary);
                    self.power
                        .render(r, t, self.focus.is_focused(self.power.id()));
                    self.settings
                        .render(r, t, self.focus.is_focused(self.settings.id()));
                }
            }
            Screen::Desktop => {
                self.render_desktop(r, size);
            }
            Screen::Stopped => {
                centered(
                    r,
                    x,
                    y - 12,
                    340,
                    "Demo ausgeschaltet",
                    t.font_heading(),
                    t.text_primary,
                );
                self.wake
                    .render(r, t, self.focus.is_focused(self.wake.id()));
            }
        }
        self.modal.render(r, t, size);
        self.rendered = Some(self.session.screen);
    }
}

impl Preview {
    fn render_desktop(&self, r: &mut Renderer<'_>, size: Size) {
        let t = &self.assets.palette;
        let bottom = size.height as i32;
        let bar_top = bottom - BAR_HEIGHT;
        let right = size.width as i32;
        r.fill_rect(
            Rect::new(0, bar_top, size.width, BAR_HEIGHT as u32),
            t.surface,
        );
        r.fill_rect(Rect::new(0, bar_top, size.width, 1), t.border);
        r.draw_text_in_rect(
            Rect::new(right - 58, bar_top + 5, 44, BAR_CONTROL),
            "11:15",
            TextAlign::Right,
            VerticalAlign::Center,
            t.font_regular(),
            t.text_primary,
        );
        let network = match self.network {
            DemoNetwork::Wifi => &self.assets.wifi,
            DemoNetwork::Ethernet => &self.assets.ethernet,
        };
        r.draw_image(
            network,
            Rect::new(right - 76, bar_top + 10, 20, 20),
            ScaleMode::Bilinear,
        );
        if self.search_open {
            let input = self.search_input.bounds();
            let button = self.search_button.bounds();
            r.fill_rounded_rect(
                Rect::new(button.x, button.y, 200, BAR_CONTROL),
                8.0,
                t.surface_hover,
            );
            self.search_input.render(
                r,
                &inset_field(t),
                self.focus.is_focused(self.search_input.id()),
            );
            if !self.search_input.text.is_empty() {
                let mut results = self.search_results().peekable();
                let rows = if results.peek().is_none() {
                    vec!["Keine Treffer"]
                } else {
                    results.collect()
                };
                let panel_y = bar_top - 8 - rows.len() as i32 * 32 - 12;
                r.fill_rounded_rect(
                    Rect::new(button.x, panel_y, 200, (rows.len() * 32 + 12) as u32),
                    8.0,
                    t.surface,
                );
                for (idx, name) in rows.iter().enumerate() {
                    r.draw_text_in_rect(
                        Rect::new(input.x - 26, panel_y + 6 + idx as i32 * 32, 172, 32),
                        name,
                        TextAlign::Left,
                        VerticalAlign::Center,
                        t.font_regular(),
                        t.text_primary,
                    );
                }
            }
        }
        self.search_button
            .render(r, t, self.focus.is_focused(self.search_button.id()));
        self.files
            .render(r, t, self.focus.is_focused(self.files.id()));
        self.desktop_settings
            .render(r, t, self.focus.is_focused(self.desktop_settings.id()));
        self.desktop_power
            .render(r, t, self.focus.is_focused(self.desktop_power.id()));
        if self.power_open {
            r.fill_rounded_rect(Self::power_menu_bounds(size), 8.0, t.surface);
            for button in &self.power_options {
                button.render(r, t, self.focus.is_focused(button.id()));
            }
        }
    }
}

fn export_frames(
    app: &mut Preview,
    root: &std::path::Path,
) -> Result<(), Box<dyn std::error::Error>> {
    std::fs::create_dir_all(root)?;
    let mut backend = HeadlessBackend::new(INITIAL.width, INITIAL.height)?;
    let save = |backend: &HeadlessBackend, label| -> Result<(), Box<dyn std::error::Error>> {
        let image = Image::from_rgba(
            INITIAL.width,
            INITIAL.height,
            backend.framebuffer.to_rgba_bytes(),
        )?;
        std::fs::write(root.join(label), encode_png(&image))?;
        Ok(())
    };
    backend.render_if_dirty(app);
    save(&backend, "01-boot.png")?;
    backend.dispatch(app, &Event::Tick { elapsed_ms: 1000 });
    backend.render_if_dirty(app);
    save(&backend, "02-login.png")?;
    app.password.set_text(DEMO_CODE);
    backend.dispatch(
        app,
        &Event::KeyDown {
            key: KeyCode::Enter,
            modifiers: Modifiers::default(),
            repeat: false,
        },
    );
    backend.render_if_dirty(app);
    if app.rendered != Some(Screen::Desktop) {
        return Err(io::Error::other("headless login did not render desktop").into());
    }
    save(&backend, "03-desktop.png")?;
    app.set_search(true);
    backend.dispatch(app, &Event::Resize { size: INITIAL });
    backend.render_if_dirty(app);
    save(&backend, "04-desktop-suche.png")?;
    app.set_search(false);
    app.set_power_menu(true);
    backend.dispatch(app, &Event::Resize { size: INITIAL });
    backend.render_if_dirty(app);
    save(&backend, "05-desktop-power.png")
}

#[cfg(windows)]
fn native_window(app: &mut Preview) -> Result<(), Box<dyn std::error::Error>> {
    oxide_gui::platform::windows::WindowsBackend::new().run(
        WindowConfig {
            title: "MOOS Desktop Preview".into(),
            width: INITIAL.width,
            height: INITIAL.height,
            min_width: 540,
            min_height: 420,
            resizable: false,
            tick_interval_ms: 50,
        },
        app,
    )?;
    if app.smoke && app.rendered != Some(Screen::Desktop) {
        return Err(io::Error::other("smoke failed to render desktop").into());
    }
    Ok(())
}

#[cfg(not(windows))]
fn native_window(_: &mut Preview) -> Result<(), Box<dyn std::error::Error>> {
    Err(
        io::Error::other("native preview needs Windows; use --frames DIR for headless rendering")
            .into(),
    )
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args_os().skip(1);
    let mut package = PathBuf::from("theme");
    let mut smoke = false;
    let mut lan_demo = false;
    let mut frames: Option<PathBuf> = None;
    while let Some(arg) = args.next() {
        if arg == "--theme" {
            package = args
                .next()
                .ok_or_else(|| io::Error::other("--theme needs a directory"))?
                .into();
        } else if arg == "--frames" {
            frames = Some(
                args.next()
                    .ok_or_else(|| io::Error::other("--frames needs a directory"))?
                    .into(),
            );
        } else if arg == "--lan-demo" {
            lan_demo = true;
        } else if arg == "--smoke" {
            smoke = true;
        } else {
            return Err(io::Error::other(
                "usage: moos-desktop-preview [--theme DIR] [--lan-demo] [--frames DIR | --smoke]",
            )
            .into());
        }
    }
    let assets = Assets::load(&package)
        .map_err(|error| io::Error::other(format!("Theme {}: {error}", package.display())))?;
    let mut app = Preview::new(assets, smoke);
    if lan_demo {
        app.network = DemoNetwork::Ethernet;
    }
    if let Some(output) = frames {
        if smoke {
            return Err(io::Error::other("--frames and --smoke are mutually exclusive").into());
        }
        export_frames(&mut app, &output)
    } else {
        native_window(&mut app)
    }
}

#[cfg(test)]
mod tests;
