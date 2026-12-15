import SwiftUI

/// "Manual entry" form for adding a kitchen item.
struct AddItemSheet: View {
    @EnvironmentObject private var state: AppState

    private var canSubmit: Bool {
        !state.form.name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    var body: some View {
        SheetHeader(
            label: "MANUAL ENTRY",
            title: "Add an item",
            intro: "Add a few details so Remmi can track freshness."
        )

        VStack(spacing: 12) {
            FormField(caption: "ITEM NAME") {
                StyledTextField(placeholder: "e.g. Broccoli", text: $state.form.name, style: .form, autoFocus: true)
            }
            HStack(alignment: .top, spacing: 9) {
                FormField(caption: "QUANTITY") {
                    StyledTextField(placeholder: "e.g. 1 head", text: $state.form.quantity, style: .form)
                }
                FormField(caption: "STORAGE") {
                    formSelect(
                        options: StorageLocation.allCases.map { (value: $0, label: $0.rawValue) },
                        selection: $state.form.location
                    )
                }
            }
            HStack(alignment: .top, spacing: 9) {
                FormField(caption: "EXPIRES IN") {
                    formSelect(
                        options: ItemForm.expiryOptions.map { (value: $0.days, label: $0.label) },
                        selection: $state.form.daysLeft
                    )
                }
                Color.clear.frame(maxWidth: .infinity, maxHeight: 0)
            }
        }
        .padding(.bottom, 20)

        SheetPrimaryButton(title: "Add to kitchen", isEnabled: canSubmit, action: state.addManualItem)
    }

    private func formSelect<Value: Hashable>(options: [(value: Value, label: String)], selection: Binding<Value>) -> some View {
        SelectField(
            options: options, selection: selection, height: 44, radius: 12, horizontalPadding: 11, fontSize: 11,
            textColor: Color(hex: 0x2B352D), fill: .white, border: Palette.controlBorder
        )
    }
}
