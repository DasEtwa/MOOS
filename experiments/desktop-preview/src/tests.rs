use super::*;

fn create() -> (Preview, HeadlessBackend) {
    let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("theme");
    (
        Preview::new(Assets::load(&path).unwrap(), false),
        HeadlessBackend::new(INITIAL.width, INITIAL.height).unwrap(),
    )
}

fn key(key: KeyCode) -> Event {
    Event::KeyDown {
        key,
        modifiers: Modifiers::default(),
        repeat: false,
    }
}

fn type_code(code: &str, app: &mut Preview, backend: &mut HeadlessBackend) {
    for ch in code.chars() {
        backend.dispatch(
            app,
            &Event::CharInput {
                ch,
                modifiers: Modifiers::default(),
            },
        );
    }
}

fn click(point: Point, app: &mut Preview, backend: &mut HeadlessBackend) {
    backend.dispatch(
        app,
        &Event::MouseDown {
            pos: point,
            button: MouseButton::Left,
            clicks: 1,
            modifiers: Modifiers::default(),
        },
    );
    backend.dispatch(
        app,
        &Event::MouseUp {
            pos: point,
            button: MouseButton::Left,
            modifiers: Modifiers::default(),
        },
    );
}

fn inside(rect: Rect) -> Point {
    Point::new(rect.x + 5, rect.y + 5)
}

fn start(app: &mut Preview, backend: &mut HeadlessBackend) {
    assert!(backend.render_if_dirty(app));
    assert_eq!(app.rendered, Some(Screen::Boot));
    backend.dispatch(app, &Event::Tick { elapsed_ms: 1000 });
    assert!(backend.render_if_dirty(app));
    assert_eq!(app.rendered, Some(Screen::Login));
}

#[test]
fn boot_and_login_keep_the_same_logo_and_enter_opens_desktop() {
    let (mut app, mut backend) = create();
    assert!(backend.render_if_dirty(&mut app));
    let before = backend.framebuffer.clone();
    backend.dispatch(&mut app, &Event::Tick { elapsed_ms: 1000 });
    assert!(backend.render_if_dirty(&mut app));
    assert!(app.focus.is_focused(app.password.id()));
    for y in 130..226 {
        for x in 402..498 {
            assert_eq!(before.get_pixel(x, y), backend.framebuffer.get_pixel(x, y));
        }
    }
    type_code("wrong", &mut app, &mut backend);
    backend.dispatch(&mut app, &key(KeyCode::Enter));
    assert!(app.wrong_code);
    assert!(app.password.text().is_empty());
    assert_eq!(app.session.screen, Screen::Login);
    type_code(DEMO_CODE, &mut app, &mut backend);
    backend.dispatch(&mut app, &key(KeyCode::Enter));
    assert!(backend.render_if_dirty(&mut app));
    assert_eq!(app.rendered, Some(Screen::Desktop));
    assert!(app.password.text().is_empty());
    click(inside(app.desktop_power.bounds()), &mut app, &mut backend);
    assert!(app.power_open);
    click(
        inside(app.power_options[0].bounds()),
        &mut app,
        &mut backend,
    );
    assert!(!app.power_open);
    assert_eq!(app.session.screen, Screen::Login);
}

#[test]
fn arrow_and_keyboard_share_the_same_demo_login() {
    let (mut app, mut backend) = create();
    start(&mut app, &mut backend);
    type_code(DEMO_CODE, &mut app, &mut backend);
    click(inside(app.arrow.bounds()), &mut app, &mut backend);
    assert_eq!(app.session.screen, Screen::Desktop);
}

#[test]
fn power_and_settings_change_only_preview_state() {
    let (mut app, mut backend) = create();
    start(&mut app, &mut backend);
    click(inside(app.settings.bounds()), &mut app, &mut backend);
    assert!(app.modal.open);
    backend.dispatch(&mut app, &key(KeyCode::Tab));
    backend.dispatch(&mut app, &key(KeyCode::Enter));
    assert!(app.reduced_motion);
    click(inside(app.power.bounds()), &mut app, &mut backend);
    assert!(app.modal.open);
    backend.dispatch(&mut app, &key(KeyCode::Escape));
    assert_eq!(app.session.screen, Screen::Login);
    click(inside(app.power.bounds()), &mut app, &mut backend);
    backend.dispatch(&mut app, &key(KeyCode::Tab));
    backend.dispatch(&mut app, &key(KeyCode::Tab));
    backend.dispatch(&mut app, &key(KeyCode::Enter));
    assert_eq!(app.session.screen, Screen::Stopped);
    backend.dispatch(&mut app, &key(KeyCode::Enter));
    assert_eq!(app.session.screen, Screen::Boot);
    assert!(backend.render_if_dirty(&mut app));
    backend.dispatch(&mut app, &Event::Tick { elapsed_ms: 1950 });
    assert_eq!(app.session.screen, Screen::Login);
}

#[test]
fn taskbar_search_expands_filters_and_closes_without_leaking_session_state() {
    let (mut app, mut backend) = create();
    start(&mut app, &mut backend);
    type_code(DEMO_CODE, &mut app, &mut backend);
    backend.dispatch(&mut app, &key(KeyCode::Enter));
    assert!(backend.render_if_dirty(&mut app));
    assert_eq!(
        backend.framebuffer.get_pixel(10, 10),
        Some(Color::rgb(0, 0, 0))
    );
    let collapsed = app.search_button.bounds();
    assert_eq!(
        collapsed.x + collapsed.width as i32 / 2,
        INITIAL.width as i32 / 2
    );
    click(inside(collapsed), &mut app, &mut backend);
    assert!(app.search_open);
    assert!(app.focus.is_focused(app.search_input.id()));
    assert!(backend.render_if_dirty(&mut app));
    assert!(
        app.files.bounds().x + (app.files.bounds().width as i32) < app.search_button.bounds().x
    );
    assert!(
        app.search_input.bounds().x + (app.search_input.bounds().width as i32)
            < app.desktop_settings.bounds().x
    );
    type_code("DATEI", &mut app, &mut backend);
    assert_eq!(app.search_results().collect::<Vec<_>>(), ["Dateien"]);
    backend.dispatch(&mut app, &key(KeyCode::Escape));
    assert!(!app.search_open);
    assert!(app.search_input.text.is_empty());
    assert!(backend.render_if_dirty(&mut app));
    click(inside(app.search_button.bounds()), &mut app, &mut backend);
    type_code("einst", &mut app, &mut backend);
    backend.dispatch(&mut app, &key(KeyCode::Enter));
    assert!(app.modal.open);
    assert!(!app.search_open);
    assert!(app.search_input.text.is_empty());
}

#[test]
fn desktop_power_menu_can_close_and_each_action_only_changes_the_demo() {
    for (index, expected) in [Screen::Login, Screen::Boot, Screen::Stopped]
        .into_iter()
        .enumerate()
    {
        let (mut app, mut backend) = create();
        start(&mut app, &mut backend);
        type_code(DEMO_CODE, &mut app, &mut backend);
        backend.dispatch(&mut app, &key(KeyCode::Enter));
        assert!(backend.render_if_dirty(&mut app));
        let button = inside(app.desktop_power.bounds());
        assert!(button.x < INITIAL.width as i32 / 2);
        click(button, &mut app, &mut backend);
        assert!(app.power_open);
        backend.dispatch(&mut app, &key(KeyCode::Escape));
        assert!(!app.power_open);
        assert_eq!(app.session.screen, Screen::Desktop);
        backend.dispatch(&mut app, &key(KeyCode::Enter));
        assert!(app.power_open);
        for _ in 0..index {
            backend.dispatch(&mut app, &key(KeyCode::Tab));
        }
        backend.dispatch(&mut app, &key(KeyCode::Enter));
        assert!(!app.power_open);
        assert_eq!(app.session.screen, expected);
    }
}
