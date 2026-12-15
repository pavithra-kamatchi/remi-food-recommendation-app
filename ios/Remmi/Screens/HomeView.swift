import SwiftUI

struct HomeView: View {
    @EnvironmentObject private var state: AppState
    private let profile = MockData.profile

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            featureCard
                .padding(.top, 22)
                .padding(.bottom, 13)
            checkInCard
            matches.padding(.top, 19)
            quickActions.padding(.top, 19)
            community.padding(.top, 19)
        }
    }

    // MARK: Header

    private var header: some View {
        HStack(alignment: .top, spacing: 0) {
            VStack(alignment: .leading, spacing: 0) {
                SectionLabel("REMMI")
                Text("Good morning, \(profile.firstName)").heading(30, lineHeight: 1.14)
                Text("Make something good from what you already have.")
                    .dmSans(12, color: Palette.subtitle)
                    .padding(.top, 7)
            }
            .frame(maxWidth: 300, alignment: .leading)
            Spacer(minLength: 0)
            Button {
                state.select(.profile)
            } label: {
                Text(profile.initials)
                    .dmSans(11, weight: 700, color: Color(hex: 0xF8F5EF))
                    .frame(width: 42, height: 42)
                    .background(Circle().fill(Color(hex: 0x36533F)))
            }
            .buttonStyle(.flat)
            .accessibilityLabel("Open profile")
        }
    }

    // MARK: Kitchen summary

    private var featureCard: some View {
        Button {
            state.showAllKitchenItems()
        } label: {
            VStack(alignment: .leading, spacing: 0) {
                Text("YOUR KITCHEN TODAY")
                    .dmSans(9, weight: 700, tracking: 0.15, color: Color(hex: 0xBFD0C0))
                // Two explicit lines (`<br />` in the design), each on a 1.25 line box.
                VStack(alignment: .leading, spacing: 0) {
                    Text("\(state.items.count) ingredients,").featureHeadline()
                    Text("plenty of possibilities.").featureHeadline()
                }
                .padding(.top, 13)
                Text("\(state.useSoon.count) ingredients are best used soon")
                    .dmSans(11, color: Color(hex: 0xD6E1D5))
                    .padding(.top, 9)
                HStack(spacing: 3) {
                    Text("View expiring ingredients").dmSans(11, weight: 700)
                    Icon(.chevron, size: 15)
                }
                .foregroundStyle(Color(hex: 0xF9F6EF))
                .padding(.top, 22)
            }
            .padding(24)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                CSSLinearGradient(angle: 145, colors: [Color(hex: 0x294936), Color(hex: 0x54705A)])
                    .clipShape(RoundedRectangle(cornerRadius: 24))
                    .boxShadow(Color(red: 46 / 255, green: 72 / 255, blue: 52 / 255, opacity: 0.16), y: 14, blur: 30)
            )
        }
        .buttonStyle(.flat)
    }

    private var checkInCard: some View {
        HStack(alignment: .top, spacing: 9) {
            Icon(.clock, size: 17).padding(.top, 1)
            VStack(alignment: .leading, spacing: 0) {
                Text("Tonight’s check-in").dmSans(12, weight: 700, color: Color(hex: 0x263129))
                if state.editingCheckIn {
                    HStack(spacing: 5) {
                        checkInSelect(CheckIn.effortOptions, selection: $state.checkIn.effort)
                        checkInSelect(CheckIn.timeOptions, selection: $state.checkIn.time)
                    }
                    .padding(.top, 6)
                } else {
                    Text("\(state.checkIn.effort) · \(state.checkIn.time)")
                        .dmSans(10, color: Color(hex: 0x79847B))
                        .padding(.top, 4)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Button {
                state.editingCheckIn.toggle()
            } label: {
                Text(state.editingCheckIn ? "Done" : "Edit")
                    .dmSans(10, weight: 700)
                    .padding(2)
            }
            .buttonStyle(.flat)
        }
        .foregroundStyle(Color(hex: 0x41644B))
        .padding(14)
        .frame(maxWidth: .infinity, minHeight: 69, alignment: .topLeading)
        .background(RoundedRectangle(cornerRadius: 16).fill(Color(hex: 0xE5EDE2)))
    }

    private func checkInSelect(_ options: [String], selection: Binding<String>) -> some View {
        SelectField(
            options: options, selection: selection, height: 28, radius: 8, horizontalPadding: 5, fontSize: 8,
            textColor: Color(hex: 0x506056), fill: Color.white.opacity(0.7), border: Color(hex: 0xCAD7C8), expands: false
        )
    }

    // MARK: Sections

    private var matches: some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionTitle(label: "COOK WITH WHAT YOU HAVE", title: "Tonight’s best matches")
            VStack(spacing: 8) {
                ForEach(state.topRecommendations) { recipe in
                    HomeRecipeRow(recipe: recipe) { state.openRecipe(recipe) }
                }
                if state.topRecommendations.isEmpty {
                    Text("Add items to your kitchen to get personalised recommendations.")
                        .dmSans(10, color: Color(hex: 0x899089))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 20)
                }
            }
        }
    }

    private var quickActions: some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionTitle(label: "QUICK ACTIONS", bottomSpacing: 8)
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
            .foregroundStyle(Color(hex: 0x496450))
            .padding(15)
            .frame(maxWidth: .infinity, minHeight: 104, alignment: .topLeading)
            .card(radius: 16, fill: Color.white.opacity(0.72), border: Color(hex: 0xE4E2DA))
        }
        .buttonStyle(.flat)
    }

    private var community: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .bottom, spacing: 0) {
                VStack(alignment: .leading, spacing: 0) {
                    SectionLabel("FROM YOUR COMMUNITY")
                    Text("Made by students").heading(17)
                }
                Spacer(minLength: 0)
                Button {
                    state.select(.recipes)
                } label: {
                    Text("See all")
                        .dmSans(10, weight: 600, color: Color(hex: 0x45624C))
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
                .clipShape(RoundedRectangle(cornerRadius: 14))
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

private extension View {
    func featureHeadline() -> some View {
        manrope(23, weight: 700, lineHeight: 1.25, tracking: -0.04, color: Color(hex: 0xF9F6EF))
    }
}
