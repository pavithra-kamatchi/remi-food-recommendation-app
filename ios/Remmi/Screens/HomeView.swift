import SwiftUI

struct HomeView: View {
    @EnvironmentObject private var state: AppState

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            useSoonBanner.padding(.top, 20)
            matches.padding(.top, 24)
            quickActions.padding(.top, 19)
            community.padding(.top, 19)
        }
    }

    // MARK: Header

    /// "Good morning" until noon, "Good afternoon" until 5 pm, then "Good evening"
    /// (which also covers the small hours).
    private var greeting: String {
        switch Calendar.current.component(.hour, from: Date()) {
        case 5..<12: "Good morning"
        case 12..<17: "Good afternoon"
        default: "Good evening"
        }
    }

    private var header: some View {
        HStack(alignment: .top, spacing: 0) {
            VStack(alignment: .leading, spacing: 0) {
                VarsityWordmark(text: "REMMI", size: 26, tracking: 4, gap: 2, line: 1.5)
                    .padding(.bottom, 10)
                Text(state.displayFirstName.map { "\(greeting), \($0)" } ?? greeting).heading(30, lineHeight: 1.14)
                Text("Make something good from what you already have.")
                    .dmSans(12, color: Palette.subtitle)
                    .italic()
                    .padding(.top, 7)
            }
            .frame(maxWidth: 300, alignment: .leading)
            Spacer(minLength: 0)
            Button {
                state.select(.profile)
            } label: {
                Group {
                    if let initials = state.displayInitials {
                        Text(initials).dmSans(11, weight: 700)
                    } else {
                        Icon(.user, size: 20)
                    }
                }
                .foregroundStyle(Color(hex: 0xF8F5EF))
                .frame(width: 42, height: 42)
                .background(Circle().fill(Palette.forest))
            }
            .buttonStyle(.flat)
            .accessibilityLabel("Open profile")
        }
    }

    // MARK: Kitchen summary

    /// One line: how many ingredients to use soon, tapping through to them.
    private var useSoonBanner: some View {
        Button {
            state.showAllKitchenItems()
        } label: {
            HStack(spacing: 10) {
                Icon(.clock, size: 17)
                Text(useSoonText).dmSans(12, weight: 700)
                Spacer(minLength: 0)
                Icon(.chevron, size: 16)
            }
            .foregroundStyle(Color(hex: 0xF9F6EF))
            .padding(.horizontal, 16)
            .frame(height: 52)
            .background(RoundedRectangle(cornerRadius: 8).fill(Palette.forest))
        }
        .buttonStyle(.flat)
    }

    private var useSoonText: String {
        if state.items.isEmpty { return "Add groceries to get started" }
        return switch state.useSoon.count {
        case 0: "Nothing to use up soon"
        case 1: "1 ingredient to use soon"
        case let count: "\(count) ingredients to use soon"
        }
    }

    private func checkInSelect(_ options: [String], selection: Binding<String>) -> some View {
        SelectField(
            options: options, selection: selection, height: 30, radius: 4, horizontalPadding: 7, fontSize: 10,
            textColor: Color(hex: 0x506056), fill: Color.white.opacity(0.7), border: Color(hex: 0xCAD7C8), expands: false
        )
    }

    // MARK: Sections

    private var matches: some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionTitle(title: "Tonight’s best matches", bottomSpacing: 8)
            // Tonight's check-in, as two small pickers that re-rank the matches.
            HStack(spacing: 6) {
                checkInSelect(CheckIn.effortOptions, selection: $state.checkIn.effort)
                checkInSelect(CheckIn.timeOptions, selection: $state.checkIn.time)
            }
            .padding(.bottom, 12)
            VStack(spacing: 8) {
                ForEach(state.topRecommendations) { recipe in
                    HomeRecipeRow(recipe: recipe) { state.openRecipe(recipe) }
                }
                if state.topRecommendations.isEmpty {
                    Text(state.items.isEmpty ? "Add or scan groceries to see recipe ideas." : "No matches yet. Add a few more groceries.")
                        .dmSans(10, color: Color(hex: 0x899089))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 20)
                }
            }
        }
    }

    private var quickActions: some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionTitle(title: "Quick actions", bottomSpacing: 10)
            HStack(spacing: 10) {
                quickAction(icon: .camera, title: "Scan groceries", subtitle: "Receipt or fridge") { state.present(.scan) }
                quickAction(icon: .plus, title: "Add an item", subtitle: "Enter it manually") { state.present(.add) }
            }
        }
    }

    private func quickAction(icon: IconName, title: String, subtitle: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: 0) {
                Icon(icon).padding(.bottom, 14)
                Text(title).dmSans(12, weight: 700, color: Color(hex: 0x273229))
                Text(subtitle)
                    .dmSans(9, color: Color(hex: 0x899089))
                    .padding(.top, 3)
            }
            .foregroundStyle(Palette.forest)
            .padding(15)
            .frame(maxWidth: .infinity, minHeight: 104, alignment: .topLeading)
            .card(radius: 8, fill: Color.white.opacity(0.72), border: Color(hex: 0xE4E2DA))
        }
        .buttonStyle(.flat)
    }

    private var community: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .bottom, spacing: 0) {
                Text("From your community").heading(19)
                Spacer(minLength: 0)
                Button {
                    state.select(.recipes)
                } label: {
                    Text("See all")
                        .dmSans(10, weight: 600, color: Palette.forest)
                        .padding(.vertical, 3)
                }
                .buttonStyle(.flat)
            }
            .padding(.bottom, 10)

            HStack(alignment: .top, spacing: 10) {
                ForEach(MockData.communityPosts) { post in
                    Button {
                        state.select(.recipes)
                    } label: {
                        CommunityCard(post: post)
                    }
                    .buttonStyle(.flat)
                }
            }
        }
    }
}

/// One tile in the "Made by students" grid.
struct CommunityCard: View {
    let post: CommunityPost

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Color.clear
                .aspectRatio(1.45, contentMode: .fit)
                .overlay {
                    Image(post.imageName)
                        .resizable()
                        .scaledToFill()
                        .accessibilityLabel(post.imageDescription)
                }
                .clipShape(RoundedRectangle(cornerRadius: 7))
            Text(post.title)
                .dmSans(11, weight: 700)
                .padding(.top, 8)
            Text(post.attribution)
                .dmSans(8, color: Color(hex: 0x858D86))
                .padding(.top, 3)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
