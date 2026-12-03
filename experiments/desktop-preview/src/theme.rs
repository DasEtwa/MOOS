use oxide_gui::prelude::*;
use std::collections::BTreeMap;
use std::fs::File;
use std::io::{self, Read};
use std::path::Path;

pub struct Assets {
    pub palette: Theme,
    pub search: Image,
    pub folder: Image,
    pub wifi: Image,
    pub ethernet: Image,
    pub logo: Image,
    pub power: Image,
    pub settings: Image,
    pub arrow: Image,
}

fn bounded_read(path: &Path, max: usize) -> io::Result<Vec<u8>> {
    let mut bytes = Vec::new();
    File::open(path)?
        .take((max + 1) as u64)
        .read_to_end(&mut bytes)?;
    if bytes.len() > max {
        return Err(invalid("theme file is too large"));
    }
    Ok(bytes)
}

fn invalid(message: impl Into<String>) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message.into())
}

fn png(root: &Path, name: &str) -> io::Result<Image> {
    let bytes = bounded_read(&root.join(name), 128 * 1024)?;
    let (w, h) =
        inspect_png_dimensions(&bytes).map_err(|error| invalid(format!("{name}: {error}")))?;
    if w > 256 || h > 256 {
        return Err(invalid(format!("{name}: exceeds 256 x 256")));
    }
    decode_png(&bytes).map_err(|error| invalid(format!("{name}: {error}")))
}

impl Assets {
    pub fn load(root: &Path) -> io::Result<Self> {
        let bytes = bounded_read(&root.join("palette.txt"), 2048)?;
        let text = std::str::from_utf8(&bytes).map_err(|_| invalid("palette is not UTF-8"))?;
        let mut values = BTreeMap::new();
        for line in text
            .lines()
            .map(str::trim)
            .filter(|line| !line.is_empty() && !line.starts_with('#'))
        {
            let (key, hex) = line
                .split_once('=')
                .ok_or_else(|| invalid("expected key=RRGGBB"))?;
            let rgb = u32::from_str_radix(hex, 16)
                .ok()
                .filter(|_| hex.len() == 6)
                .ok_or_else(|| invalid(format!("invalid color: {key}")))?;
            if values
                .insert(
                    key,
                    Color::rgb((rgb >> 16) as u8, (rgb >> 8) as u8, rgb as u8),
                )
                .is_some()
            {
                return Err(invalid(format!("duplicate color: {key}")));
            }
        }
        let color = |key| {
            values
                .get(key)
                .copied()
                .ok_or_else(|| invalid(format!("missing color: {key}")))
        };
        let mut base = Theme::dark().with_accent(color("accent")?);
        base.background = color("background")?;
        base.surface = color("panel")?;
        base.surface_alt = base.surface;
        base.input_bg = base.surface;
        base.border = color("border")?;
        base.border_strong = color("border_strong")?;
        base.border_focused = color("accent")?;
        base.surface_hover = color("hover")?;
        base.text_disabled = color("muted")?;
        base.text_primary = color("ink")?;
        base.text_secondary = color("muted")?;
        Ok(Self {
            palette: base,
            search: png(root, "search.png")?,
            folder: png(root, "folder.png")?,
            wifi: png(root, "network.png")?,
            ethernet: png(root, "ethernet.png")?,
            logo: png(root, "sprout.png")?,
            power: png(root, "power.png")?,
            settings: png(root, "settings.png")?,
            arrow: png(root, "arrow.png")?,
        })
    }
}
