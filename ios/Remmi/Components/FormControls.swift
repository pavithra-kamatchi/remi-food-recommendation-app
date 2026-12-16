import SwiftUI

/// Appearance of a single-line text input, taken from the matching CSS rule.
struct FieldStyle {
    var height: CGFloat
    var radius: CGFloat
    var horizontalPadding: CGFloat
    var fontSize: CGFloat = 11
    var textColor: Color
    var fill: Color
    var placeholderColor: Color?
    var showsFocusRing = true

    /// `.form-grid input`
    static let form = FieldStyle(height: 44, radius: 12, horizontalPadding: 11, textColor: Color(hex: 0x2B352D), fill: .white)
    /// Login screen fields: the form style with square corners.
    static let login = FieldStyle(height: 44, radius: 0, horizontalPadding: 11, textColor: Color(hex: 0x2B352D), fill: .white)
    /// `.grocery-add input`
    static let grocery = FieldStyle(height: 48, radius: 15, horizontalPadding: 14, textColor: Color(hex: 0x29332B), fill: Color.white.opacity(0.8))
}

/// A bordered text field with the web build's focus treatment
/// (green border plus a soft 3pt ring).
struct StyledTextField: View {
    let placeholder: String
    @Binding var text: String
    var style: FieldStyle
    var autoFocus = false
    var onSubmit: () -> Void = {}

    @FocusState private var focused: Bool

    var body: some View {
        TextField(
            "",
            text: $text,
            prompt: Text(placeholder).foregroundStyle(style.placeholderColor ?? style.textColor.opacity(0.5))
        )
        .textFieldStyle(.plain)
        .dmSans(style.fontSize, color: style.textColor)
        .tint(style.textColor)
        .focused($focused)
        .submitLabel(.done)
        .onSubmit(onSubmit)
        .padding(.horizontal, style.horizontalPadding + 1)
        .frame(height: style.height)
        .contentShape(Rectangle())
        .onTapGesture { focused = true }
        .card(radius: style.radius, fill: style.fill, border: focused ? Palette.focusBorder : Palette.controlBorder)
        .background {
            if focused && style.showsFocusRing {
                // A square field gets a square ring.
                RoundedRectangle(cornerRadius: style.radius > 0 ? style.radius + 3 : 0)
                    .fill(Palette.focusRing)
                    .padding(-3)
            }
        }
        .onAppear {
            if autoFocus {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { focused = true }
            }
        }
    }
}

/// A `<select>` rendered as a bordered box that opens a native menu.
struct SelectField<Value: Hashable>: View {
    let options: [(value: Value, label: String)]
    @Binding var selection: Value
    var height: CGFloat
    var radius: CGFloat
    var horizontalPadding: CGFloat
    var fontSize: CGFloat
    var textColor: Color
    var fill: Color
    var border: Color
    var expands = true

    private var currentLabel: String {
        options.first { $0.value == selection }?.label ?? ""
    }

    var body: some View {
        Menu {
            Picker("", selection: $selection) {
                ForEach(options, id: \.value) { option in
                    Text(option.label).tag(option.value)
                }
            }
        } label: {
            HStack(spacing: 4) {
                Text(currentLabel)
                    .dmSans(fontSize, color: textColor)
                    .lineLimit(1)
                if expands { Spacer(minLength: 0) }
                Icon(.chevron, size: max(9, fontSize + 1))
                    .rotationEffect(.degrees(90))
                    .foregroundStyle(textColor)
            }
            .padding(.horizontal, horizontalPadding + 1)
            .frame(maxWidth: expands ? .infinity : nil)
            .frame(height: height)
            .card(radius: radius, fill: fill, border: border)
            .contentShape(Rectangle())
        }
        .menuIndicator(.hidden)
        .buttonStyle(.flat)
        .tint(textColor)
    }
}

extension SelectField where Value == String {
    init(
        options: [String], selection: Binding<String>, height: CGFloat, radius: CGFloat, horizontalPadding: CGFloat,
        fontSize: CGFloat, textColor: Color, fill: Color, border: Color, expands: Bool = true
    ) {
        self.init(
            options: options.map { (value: $0, label: $0) }, selection: selection, height: height, radius: radius,
            horizontalPadding: horizontalPadding, fontSize: fontSize, textColor: textColor, fill: fill, border: border,
            expands: expands
        )
    }
}

/// `.form-grid label`: caption above a control.
struct FormField<Control: View>: View {
    let caption: String
    @ViewBuilder let control: Control

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(caption).dmSans(8, weight: 700, tracking: 0.1, color: Color(hex: 0x758078))
            control
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
