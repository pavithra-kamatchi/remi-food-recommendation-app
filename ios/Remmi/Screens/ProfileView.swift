import SwiftUI

struct ProfileView: View {
    private let profile = MockData.profile

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SimpleHeader(label: "ACCOUNT", title: "Profile")
            profileCard.padding(.top, 25)
            impactCard
                .padding(.top, 13)
                .padding(.bottom, 30)
            settings
        }
    }

    private var profileCard: some View {
        HStack(spacing: 0) {
            Text(profile.initials)
                .dmSans(12, weight: 700, color: .white)
                .frame(width: 53, height: 53)
                .background(Circle().fill(Color(hex: 0x36533F)))
            VStack(alignment: .leading, spacing: 0) {
                Text(profile.fullName).dmSans(14, weight: 700)
                Text(profile.plan)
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
            ForEach(profile.stats) { stat in
                VStack(spacing: 0) {
                    Text(stat.value).manrope(17, weight: 700, color: Color(hex: 0x36533F))
                    Text(stat.label)
                        .dmSans(8, color: Color(hex: 0x7C887E))
                        .padding(.top, 2)
                }
                .frame(maxWidth: .infinity)
                .overlay(alignment: .trailing) {
                    if stat.id != profile.stats.last?.id {
                        Rectangle().fill(Color(hex: 0xCCD9CA)).frame(width: 1)
                    }
                }
            }
        }
        .padding(.vertical, 16)
        .padding(.horizontal, 5)
        .background(RoundedRectangle(cornerRadius: 18).fill(Palette.mintFill))
    }

    private var settings: some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionLabel("PREFERENCES", bottomSpacing: 9)
            ForEach(profile.preferences, id: \.self) { label in
                // These rows are placeholders in the design and have no destination yet.
                Button {} label: {
                    VStack(spacing: 0) {
                        HStack(spacing: 0) {
                            Text(label).dmSans(12, weight: 600, color: Color(hex: 0x303A32))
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
        }
    }
}
