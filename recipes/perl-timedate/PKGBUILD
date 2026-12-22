# Maintainer: Felix Yan <felixonmars@gmail.com>
# Contributor: Kevin Piche <kevin@archlinux.org>
# Contributor: Manolis Tzanidakis

pkgname=perl-timedate
pkgver=2.40
pkgrel=1
pkgdesc="Date formating subroutines"
arch=('any')
license=('GPL-1.0-or-later' 'Artistic-1.0-Perl')
url="https://search.cpan.org/dist/TimeDate/"
depends=('perl')
makedepends=('git')
replaces=('timedate')
provides=('timedate')
options=('!emptydirs')
source=("git+https://github.com/cpan-authors/TimeDate.git#tag=v$pkgver")
sha512sums=('cd024a09706851fe7f79221a42b45f6ac3dddf9c4a93faa513a95f8dc8f3141b0de26207bbaa3643f37a160fa955fd525439cb327bf04b583052662fe756ef7c')

build() {
  cd TimeDate
  perl Makefile.PL INSTALLDIRS=vendor
  make
}

check() {
  cd TimeDate
  make test
}

package() {
  cd TimeDate
  make install DESTDIR="$pkgdir"
}
