import SwiftUI

struct ProfileView: View {
    @EnvironmentObject private var state: AppState
    private let profile = MockData.profile
    @State private var confirmingSignOut = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SimpleHeader(label: "ACCOUNT", title: "Profile")
            profileCard.padding(.top, 25)
            impactCard
                .padding(.top, 13)
                .padding(.bottom, 30)
            settings
            communitySection
                .padding(.top, 24)
        }
    }

    private var profileCard: some View {
        HStack(spacing: 0) {
            Text(state.displayInitials)
                .dmSans(12, weight: 700, color: .white)
                .frame(width: 53, height: 53)
                .background(Circle().fill(Color(hex: 0x36533F)))
            VStack(alignment: .leading, spacing: 0) {
                Text(state.displayFullName).dmSans(14, weight: 700)
                Text(state.currentUser?.email ?? profile.plan)
                    .dmSans(10, color: Color(hex: 0x899089))
                    .padding(.top, 3)
            }
            .padding(.leading, 13)
            .frame(maxWidth: .infinity, alignment: .leading)
            Icon(.chevron, size: 18).foregroundStyle(Color(hex: 0x9CA39D))
        }
        .padding(18)
        .card(radius: 20, fill: Palette.cardFill, border: Palette.cardBorder)
    }

    private var impactCard: some View {
        HStack(spacing: 0) {
            VStack(spacing: 0) {
                Text("\(state.items.count)").manrope(17, weight: 700, color: Color(hex: 0x36533F))
                Text("items tracked")
                    .dmSans(8, color: Color(hex: 0x7C887E))
                    .padding(.top, 2)
            }
            .frame(maxWidth: .infinity)
            .overlay(alignment: .trailing) {
                Rectangle().fill(Color(hex: 0xCCD9CA)).frame(width: 1)
            }

            VStack(spacing: 0) {
                Text("\(state.cookedRecipes.count)").manrope(17, weight: 700, color: Color(hex: 0x36533F))
                Text("meals made")
                    .dmSans(8, color: Color(hex: 0x7C887E))
                    .padding(.top, 2)
            }
            .frame(maxWidth: .infinity)
            .overlay(alignment: .trailing) {
                Rectangle().fill(Color(hex: 0xCCD9CA)).frame(width: 1)
            }

            VStack(spacing: 0) {
                Text("\(state.useSoon.count)").manrope(17, weight: 700, color: Color(hex: 0x36533F))
                Text("expiring soon")
                    .dmSans(8, color: Color(hex: 0x7C887E))
                    .padding(.top, 2)
            }
            .frame(maxWidth: .infinity)
        }
        .padding(.vertical, 16)
        .padding(.horizontal, 5)
        .background(RoundedRectangle(cornerRadius: 18).fill(Palette.mintFill))
    }

    private var settings: some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionLabel("PREFERENCES", bottomSpacing: 9)

            // Diet & allergies - opens the preferences editor
            preferenceRow("Diet & allergies", detail: preferenceSummary) {
                state.present(.preferences)
            }

            // Cooking ability display
            preferenceRow("Cooking ability", detail: state.userPreferences.cookingAbility) {
                state.present(.preferences)
            }

            // Fitness goal display
            preferenceRow("Fitness goal", detail: state.userPreferences.fitnessGoal) {
                state.present(.preferences)
            }
        }
    }

    private var preferenceSummary: String {
        if state.userPreferences.dietaryRestrictions.isEmpty {
            return "None set"
        }
        return state.userPreferences.dietaryRestrictions.joined(separator: ", ")
    }

    private func preferenceRow(_ label: String, detail: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(spacing: 0) {
                HStack(spacing: 0) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(label).dmSans(12, weight: 600, color: Color(hex: 0x303A32))
                        Text(detail)
                            .dmSans(9, color: Color(hex: 0x899089))
                            .lineLimit(1)
                    }
                    Spacer(minLength: 0)
                    Icon(.chevron, size: 17).foregroundStyle(Color(hex: 0x9BA29C))
                }
                .padding(.horizontal, 3)
                .frame(height: 54)
                Rectangle().fill(Color(hex: 0xE5E3DC)).frame(height: 1)
            }
        }
        .buttonStyle(.flat)
    }

    private var communitySection: some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionLabel("COMMUNITY", bottomSpacing: 9)

            Button {
                state.present(.addRecipe)
            } label: {
                HStack(spacing: 10) {
                    Icon(.plus, size: 18)
                        .foregroundStyle(Color(hex: 0x48654F))
                        .frame(width: 38, height: 38)
                        .background(RoundedRectangle(cornerRadius: 11).fill(Palette.mintFill))
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Share a recipe").dmSans(12, weight: 700)
                        Text("Help other students discover new meals")
                            .dmSans(9, color: Color(hex: 0x899089))
                    }
                    Spacer(minLength: 0)
                    Icon(.chevron, size: 17).foregroundStyle(Color(hex: 0x9BA29C))
                }
                .padding(13)
                .card(radius: 17, fill: Palette.cardFill, border: Palette.cardBorder)
            }
            .buttonStyle(.flat)

            if !state.communityRecipes.isEmpty {
                Text("\(state.communityRecipes.count) recipe\(state.communityRecipes.count == 1 ? "" : "s") shared")
                    .dmSans(9, color: Color(hex: 0x477052))
                    .padding(.top, 10)
            }

            accountButton
                .padding(.top, 12)
        }
    }

    /// Sign out when signed in (after a confirmation); otherwise sign in, which needs the Remmi server.
    @ViewBuilder
    private var accountButton: some View {
        if state.isLoggedIn {
            accountRow(icon: "rectangle.portrait.and.arrow.forward", title: "Sign out",
                       subtitle: state.currentUser.map { "Signed in as \($0.email)" } ?? "Switch to offline mode",
                       tint: Color(hex: 0x9A594B), fill: Color(hex: 0xF5EBE8)) {
                confirmingSignOut = true
            }
            .alert("Sign out of Remmi?", isPresented: $confirmingSignOut) {
                Button("Sign out", role: .destructive) { state.logout() }
                Button("Cancel", role: .cancel) {}
            } message: {
                Text("Your account's kitchen and grocery list stay saved on the server. This phone goes back to the sign-in screen.")
            }
        } else {
            VStack(alignment: .leading, spacing: 8) {
                accountRow(icon: "person.crop.circle.badge.checkmark", title: "Sign in",
                           subtitle: "Sync your kitchen and rate recipes",
                           tint: Color(hex: 0x36533F), fill: Palette.mintFill) {
                    state.showSignIn()
                }
                if let message = state.signInMessage {
                    Text(message)
                        .dmSans(9, lineHeight: 1.4, color: Color(hex: 0x7E4A3F))
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private func accountRow(icon: String, title: String, subtitle: String, tint: Color, fill: Color,
                            action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 10) {
                Image(systemName: icon)
                    .foregroundStyle(tint)
                    .frame(width: 38, height: 38)
                    .background(RoundedRectangle(cornerRadius: 11).fill(fill))
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).dmSans(12, weight: 700, color: tint)
                    Text(subtitle)
                        .dmSans(9, color: Color(hex: 0x899089))
                        .lineLimit(1)
                }
                Spacer(minLength: 0)
            }
            .padding(13)
            .card(radius: 17, fill: Palette.cardFill, border: Palette.cardBorder)
        }
        .buttonStyle(.flat)
    }
}
