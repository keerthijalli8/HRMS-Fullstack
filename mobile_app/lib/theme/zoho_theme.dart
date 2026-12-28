import 'package:flutter/material.dart';

/// Zoho-inspired palette: a confident blue primary, the four brand accents
/// (red, green, blue, yellow) for status and categories, and soft neutrals.
class Z {
  Z._();

  // Primary blue family
  static const primary = Color(0xFF226DB4);
  static const primaryDark = Color(0xFF1A548C);
  static const navy = Color(0xFF173B6C);
  static const primaryLight = Color(0xFFE8F1FB);
  static const primarySoft = Color(0xFFCFE2F7);

  // Brand accents
  static const red = Color(0xFFE42527);
  static const green = Color(0xFF089949);
  static const yellow = Color(0xFFF9B21D);
  static const orange = Color(0xFFE8730C);
  static const purple = Color(0xFF6B4FBB);
  static const teal = Color(0xFF0F9D9A);

  // Tints for status pills
  static const redLight = Color(0xFFFDECEC);
  static const greenLight = Color(0xFFE6F6EE);
  static const yellowLight = Color(0xFFFFF6E0);
  static const orangeLight = Color(0xFFFDF0E5);
  static const purpleLight = Color(0xFFF0ECFA);

  // Neutrals
  static const bg = Color(0xFFF4F6F9);
  static const surface = Colors.white;
  static const border = Color(0xFFE3E8EF);
  static const divider = Color(0xFFEDF0F4);
  static const text = Color(0xFF1F2937);
  static const textMuted = Color(0xFF6B7280);
  static const textFaint = Color(0xFF9CA3AF);

  static const headerGradient = LinearGradient(
    begin: Alignment.topLeft,
    end: Alignment.bottomRight,
    colors: [navy, primary],
  );

  /// Stable avatar colour per name, like Zoho's coloured initials.
  static const _avatarColors = [primary, green, orange, purple, teal, red, Color(0xFF2B8A3E), Color(0xFFB35C00)];
  static Color avatarColor(String seed) {
    var h = 0;
    for (final c in seed.codeUnits) {
      h = (h * 31 + c) & 0x7fffffff;
    }
    return _avatarColors[h % _avatarColors.length];
  }

  static Color tint(Color c, double opacity) => c.withAlpha((opacity * 255).round());
}

ThemeData buildZohoTheme() {
  final scheme = ColorScheme.fromSeed(
    seedColor: Z.primary,
    brightness: Brightness.light,
  ).copyWith(
    primary: Z.primary,
    onPrimary: Colors.white,
    secondary: Z.green,
    error: Z.red,
    surface: Z.surface,
  );
  final outline = OutlineInputBorder(
    borderRadius: BorderRadius.circular(10),
    borderSide: const BorderSide(color: Z.border),
  );
  return ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    scaffoldBackgroundColor: Z.bg,
    fontFamily: null,
    dividerColor: Z.divider,
    appBarTheme: const AppBarTheme(
      backgroundColor: Z.surface,
      foregroundColor: Z.text,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      scrolledUnderElevation: 0.5,
      centerTitle: false,
      titleTextStyle: TextStyle(color: Z.text, fontSize: 18, fontWeight: FontWeight.w700),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: Z.surface,
      surfaceTintColor: Colors.transparent,
      indicatorColor: Z.primaryLight,
      elevation: 3,
      height: 66,
      labelTextStyle: WidgetStateProperty.resolveWith((states) => TextStyle(
            fontSize: 11.5,
            fontWeight: states.contains(WidgetState.selected) ? FontWeight.w700 : FontWeight.w500,
            color: states.contains(WidgetState.selected) ? Z.primary : Z.textMuted,
          )),
      iconTheme: WidgetStateProperty.resolveWith((states) => IconThemeData(
            color: states.contains(WidgetState.selected) ? Z.primary : Z.textMuted,
          )),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: Z.surface,
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
      border: outline,
      enabledBorder: outline,
      focusedBorder: outline.copyWith(borderSide: const BorderSide(color: Z.primary, width: 1.6)),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: Z.primary,
        foregroundColor: Colors.white,
        minimumSize: const Size(0, 46),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
        textStyle: const TextStyle(fontWeight: FontWeight.w700),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: Z.primary,
        minimumSize: const Size(0, 46),
        side: const BorderSide(color: Z.border),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
        textStyle: const TextStyle(fontWeight: FontWeight.w700),
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(foregroundColor: Z.primary, textStyle: const TextStyle(fontWeight: FontWeight.w700)),
    ),
    chipTheme: ChipThemeData(
      backgroundColor: Z.surface,
      selectedColor: Z.primaryLight,
      side: const BorderSide(color: Z.border),
      labelStyle: const TextStyle(fontSize: 12.5, color: Z.text, fontWeight: FontWeight.w600),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
      showCheckmark: false,
    ),
    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? Colors.white : null),
      trackColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? Z.primary : null),
    ),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: Z.text,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
    ),
    progressIndicatorTheme: const ProgressIndicatorThemeData(color: Z.primary),
  );
}

// ---------------------------------------------------------------------------
// Shared building blocks used by the admin screens.
// ---------------------------------------------------------------------------

class ZCard extends StatelessWidget {
  final Widget child;
  final EdgeInsetsGeometry padding;
  final EdgeInsetsGeometry margin;
  final VoidCallback? onTap;
  final Color color;
  const ZCard({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(16),
    this.margin = const EdgeInsets.only(bottom: 12),
    this.onTap,
    this.color = Z.surface,
  });

  @override
  Widget build(BuildContext context) => Padding(
        padding: margin,
        child: Material(
          color: color,
          borderRadius: BorderRadius.circular(14),
          child: InkWell(
            borderRadius: BorderRadius.circular(14),
            onTap: onTap,
            child: Container(
              padding: padding,
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(14),
                border: Border.all(color: Z.border),
              ),
              child: child,
            ),
          ),
        ),
      );
}

class StatusPill extends StatelessWidget {
  final String label;
  final Color color;
  final bool dot;
  const StatusPill(this.label, this.color, {super.key, this.dot = true});

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
        decoration: BoxDecoration(
          color: Z.tint(color, .12),
          borderRadius: BorderRadius.circular(20),
        ),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          if (dot) ...[
            Container(width: 6, height: 6, decoration: BoxDecoration(color: color, shape: BoxShape.circle)),
            const SizedBox(width: 5),
          ],
          Text(label, style: TextStyle(color: color, fontSize: 11, fontWeight: FontWeight.w700)),
        ]),
      );
}

class SectionHeader extends StatelessWidget {
  final String title;
  final String? action;
  final VoidCallback? onAction;
  const SectionHeader(this.title, {super.key, this.action, this.onAction});

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(2, 10, 2, 10),
        child: Row(children: [
          Expanded(
            child: Text(title, style: const TextStyle(fontSize: 15.5, fontWeight: FontWeight.w800, color: Z.text)),
          ),
          if (action != null)
            InkWell(
              onTap: onAction,
              borderRadius: BorderRadius.circular(6),
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 2),
                child: Text(action!, style: const TextStyle(color: Z.primary, fontWeight: FontWeight.w700, fontSize: 13)),
              ),
            ),
        ]),
      );
}

class InitialsAvatar extends StatelessWidget {
  final String name;
  final double radius;
  final Widget? badge;
  const InitialsAvatar(this.name, {super.key, this.radius = 22, this.badge});

  static String initialsOf(String name) {
    final parts = name.trim().split(RegExp(r'\s+')).where((p) => p.isNotEmpty).toList();
    if (parts.isEmpty) return '?';
    if (parts.length == 1) return parts.first[0].toUpperCase();
    return (parts.first[0] + parts.last[0]).toUpperCase();
  }

  @override
  Widget build(BuildContext context) {
    final color = Z.avatarColor(name);
    final avatar = CircleAvatar(
      radius: radius,
      backgroundColor: Z.tint(color, .14),
      child: Text(
        initialsOf(name),
        style: TextStyle(color: color, fontWeight: FontWeight.w800, fontSize: radius * .72),
      ),
    );
    if (badge == null) return avatar;
    return Stack(clipBehavior: Clip.none, children: [
      avatar,
      Positioned(right: -1, bottom: -1, child: badge!),
    ]);
  }
}

class StatusDot extends StatelessWidget {
  final Color color;
  final double size;
  const StatusDot(this.color, {super.key, this.size = 12});
  @override
  Widget build(BuildContext context) => Container(
        width: size,
        height: size,
        decoration: BoxDecoration(
          color: color,
          shape: BoxShape.circle,
          border: Border.all(color: Colors.white, width: 2),
        ),
      );
}

class IconTile extends StatelessWidget {
  final IconData icon;
  final Color color;
  final double size;
  const IconTile(this.icon, this.color, {super.key, this.size = 40});
  @override
  Widget build(BuildContext context) => Container(
        width: size,
        height: size,
        decoration: BoxDecoration(color: Z.tint(color, .12), borderRadius: BorderRadius.circular(size * .3)),
        child: Icon(icon, color: color, size: size * .52),
      );
}

/// Pulsing "live" indicator for real-time sections.
class LiveBadge extends StatefulWidget {
  final String label;
  final Color color;
  const LiveBadge({super.key, this.label = 'LIVE', this.color = Z.green});
  @override
  State<LiveBadge> createState() => _LiveBadgeState();
}

class _LiveBadgeState extends State<LiveBadge> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: const Duration(milliseconds: 1100))
    ..repeat(reverse: true);
  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Row(mainAxisSize: MainAxisSize.min, children: [
        FadeTransition(
          opacity: Tween(begin: .35, end: 1.0).animate(_c),
          child: Container(width: 8, height: 8, decoration: BoxDecoration(color: widget.color, shape: BoxShape.circle)),
        ),
        const SizedBox(width: 5),
        Text(widget.label, style: TextStyle(color: widget.color, fontSize: 10.5, fontWeight: FontWeight.w800, letterSpacing: .8)),
      ]);
}

class EmptyState extends StatelessWidget {
  final IconData icon;
  final String title;
  final String message;
  const EmptyState({super.key, required this.icon, required this.title, required this.message});
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 36, horizontal: 24),
        child: Column(children: [
          IconTile(icon, Z.primary, size: 56),
          const SizedBox(height: 14),
          Text(title, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15)),
          const SizedBox(height: 6),
          Text(message, textAlign: TextAlign.center, style: const TextStyle(color: Z.textMuted, height: 1.4)),
        ]),
      );
}

class InfoRow extends StatelessWidget {
  final IconData icon;
  final String label;
  final String value;
  const InfoRow(this.icon, this.label, this.value, {super.key});
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 9),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(icon, size: 19, color: Z.textMuted),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(label, style: const TextStyle(fontSize: 11.5, color: Z.textMuted)),
              const SizedBox(height: 2),
              Text(value, style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: Z.text)),
            ]),
          ),
        ]),
      );
}
