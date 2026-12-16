import SwiftUI

/// Login / Register screen shown when user isn't authenticated and backend is available.
struct LoginView: View {
    @EnvironmentObject private var state: AppState
    @State private var isRegistering = false
    @State private var email = ""
    @State private var username = ""
    @State private var password = ""
    @State private var firstName = ""
    @State private var isLoading = false
    @State private var errorMessage: String?

    var body: some View {
        VStack(spacing: 0) {
            Spacer()

            // Logo area
            VStack(spacing: 0) {
                Icon(.recipes, size: 48)
                    .foregroundStyle(Color(hex: 0x36533F))
                    .frame(width: 80, height: 80)
                    .background(Circle().fill(Color(hex: 0xE5EDE2)))

                Text("Remmi").manrope(32, weight: 700, color: Color(hex: 0x273129))
                    .padding(.top, 16)
                Text("Cook smarter with what you have")
                    .dmSans(12, color: Color(hex: 0x899089))
                    .padding(.top, 4)
            }

            Spacer().frame(height: 40)

            // Form
            VStack(spacing: 14) {
                if isRegistering {
                    FormField(caption: "FIRST NAME") {
                        StyledTextField(placeholder: "Your first name", text: $firstName, style: .form)
                    }
                    FormField(caption: "USERNAME") {
                        StyledTextField(placeholder: "Choose a username", text: $username, style: .form)
                    }
                }

                FormField(caption: "EMAIL") {
                    StyledTextField(placeholder: "you@cornell.edu", text: $email, style: .form)
                }

                FormField(caption: "PASSWORD") {
                    SecureField("Password", text: $password)
                        .dmSans(11)
                        .padding(.horizontal, 11)
                        .frame(height: 44)
                        .background(
                            RoundedRectangle(cornerRadius: 12)
                                .fill(.white)
                                .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Palette.controlBorder, lineWidth: 1))
                        )
                }

                if let error = errorMessage {
                    Text(error)
                        .dmSans(10, color: Color(hex: 0xB3594B))
                        .frame(maxWidth: .infinity, alignment: .leading)
                }

                Button {
                    Task { await submit() }
                } label: {
                    if isLoading {
                        ProgressView()
                            .progressViewStyle(.circular)
                            .tint(.white)
                            .frame(maxWidth: .infinity, minHeight: 50)
                    } else {
                        Text(isRegistering ? "Create account" : "Sign in")
                            .dmSans(13, weight: 700, color: .white)
                            .frame(maxWidth: .infinity, minHeight: 50)
                    }
                }
                .background(RoundedRectangle(cornerRadius: 16).fill(Palette.forest))
                .buttonStyle(.flat)
                .disabled(isLoading)
                .padding(.top, 6)

                Button {
                    withAnimation { isRegistering.toggle() }
                    errorMessage = nil
                } label: {
                    Text(isRegistering ? "Already have an account? Sign in" : "Don't have an account? Register")
                        .dmSans(10, weight: 600, color: Color(hex: 0x45624C))
                        .padding(.vertical, 8)
                }
                .buttonStyle(.flat)
            }
            .padding(.horizontal, 24)

            Spacer()

            // Skip button for offline mode
            Button {
                state.skipLogin()
            } label: {
                Text("Continue without an account")
                    .dmSans(10, color: Color(hex: 0x899089))
                    .padding(.vertical, 12)
            }
            .buttonStyle(.flat)
        }
        .padding(.horizontal, 20)
        .background(Palette.page.ignoresSafeArea())
    }

    private func submit() async {
        guard !email.isEmpty, !password.isEmpty else {
            errorMessage = "Please fill in all fields."
            return
        }

        isLoading = true
        errorMessage = nil

        do {
            let api = APIService.shared
            if isRegistering {
                guard !firstName.isEmpty, !username.isEmpty else {
                    errorMessage = "Please fill in all fields."
                    isLoading = false
                    return
                }
                let response = try await api.register(
                    email: email, username: username,
                    password: password, firstName: firstName
                )
                await MainActor.run {
                    state.didLogin(user: response.user)
                }
            } else {
                let response = try await api.login(email: email, password: password)
                await MainActor.run {
                    state.didLogin(user: response.user)
                }
            }
        } catch {
            errorMessage = error.localizedDescription
        }

        isLoading = false
    }
}
