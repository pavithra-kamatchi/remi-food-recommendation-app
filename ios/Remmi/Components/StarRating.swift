import SwiftUI

/// A 5-star rating input component for recipe ratings.
struct StarRating: View {
    @Binding var rating: Double
    var maxRating = 5
    var size: CGFloat = 24
    var spacing: CGFloat = 4
    var filledColor = Color(hex: 0xD4A843)
    var emptyColor = Color(hex: 0xD5D8D1)

    var body: some View {
        HStack(spacing: spacing) {
            ForEach(1...maxRating, id: \.self) { star in
                Image(systemName: starImage(for: star))
                    .resizable()
                    .frame(width: size, height: size)
                    .foregroundStyle(Double(star) <= rating ? filledColor : emptyColor)
                    .onTapGesture {
                        withAnimation(.easeInOut(duration: 0.15)) {
                            rating = Double(star)
                        }
                    }
            }
        }
    }

    private func starImage(for star: Int) -> String {
        if Double(star) <= rating {
            return "star.fill"
        } else if Double(star) - 0.5 <= rating {
            return "star.leadinghalf.filled"
        }
        return "star"
    }
}

/// A compact, read-only star display.
struct StarDisplay: View {
    let rating: Double
    var size: CGFloat = 12

    var body: some View {
        HStack(spacing: 2) {
            ForEach(1...5, id: \.self) { star in
                Image(systemName: Double(star) <= rating ? "star.fill" : "star")
                    .resizable()
                    .frame(width: size, height: size)
                    .foregroundStyle(Double(star) <= rating ? Color(hex: 0xD4A843) : Color(hex: 0xD5D8D1))
            }
            if rating > 0 {
                Text(String(format: "%.1f", rating))
                    .dmSans(9, color: Color(hex: 0x899089))
            }
        }
    }
}
