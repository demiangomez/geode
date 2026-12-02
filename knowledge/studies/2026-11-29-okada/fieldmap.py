"""Render a constraint's field on its mask grid: current operator vs dislocation-mean, from stacked values."""
import sys, warnings; warnings.filterwarnings('ignore')
import numpy as np
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
import cartopy.crs as ccrs, cartopy.feature as cfeature
from geode.Utils import azimuthal_equidistant
from lib import sw_predict, okada_matrix, patch_grid, laplacian, dedup, xy
from methods import RECORDS, META, NU

OUT = '/tmp/claude-1001/-home-demian-geode/595ab006-b251-4fad-9c41-036180b962ab/scratchpad/okada'


def fields(rec, plane, lam=10, size=1.0):
    stns = rec['stations']
    src = dedup(rec, list(range(len(stns))))
    vals = np.array([stns[j]['stacked'] for j in src]).T
    sigs = np.array([stns[j]['stacked_sig'] for j in src]).T
    gx, gy = azimuthal_equidistant(np.array(rec['lon']), np.array(rec['lat']), rec['grid_lon'], rec['grid_lat'])
    cur = sw_predict(rec, META, src, gx, gy, vals)
    # dislocation mean on `plane`, weighted by the stacked sigmas, plus exact SW of the residual
    strike, dip = rec['strike'][plane], rec['dip'][plane]
    patches = patch_grid(rec['along_strike'] * size, rec['down_dip'] * size, 10, 5)
    xs, ys = xy(rec, src)
    G = okada_matrix(xs, ys, rec['depth'], strike, dip, patches, NU, True)
    d = np.concatenate(vals); w = 1.0 / (np.concatenate(sigs) ** 2 + 0.001 ** 2)
    A = (G.T * w) @ G; L = laplacian(10, 5); LtL = L.T @ L
    sc = np.trace(A) / np.trace(LtL)
    s = np.linalg.solve(A + lam * sc * LtL + 1e-6 * sc * np.eye(len(A)), (G.T * w) @ d)
    Gg = okada_matrix(gx, gy, rec['depth'], strike, dip, patches, NU, True)
    M = len(gx)
    mean = (Gg @ s).reshape(3, M)
    res = vals - (G @ s).reshape(3, len(src))
    new = mean + sw_predict(rec, META, src, gx, gy, res)
    return src, vals, cur, new, mean


def draw(rec, plane, tag):
    src, vals, cur, new, mean = fields(rec, plane)
    stns = rec['stations']
    slon = np.array([stns[j]['lon'] for j in src]); slat = np.array([stns[j]['lat'] for j in src])
    fig, axes = plt.subplots(2, 3, figsize=(16, 10), subplot_kw={'projection': ccrs.PlateCarree()})
    vmax_h = np.percentile(np.abs(np.r_[cur[:2].ravel(), new[:2].ravel()]), 98) * 1000
    vmax_u = np.percentile(np.abs(np.r_[cur[2], new[2]]), 98) * 1000
    for row, (name, f) in enumerate((('current (SW + compensator)', cur),
                                     (f'dislocation mean, plane {plane} + SW residual', new))):
        for col, comp in enumerate(('East', 'North', 'Up')):
            ax = axes[row, col]
            ax.add_feature(cfeature.COASTLINE.with_scale('50m'), lw=0.6)
            v = f[col] * 1000
            vm = vmax_u if col == 2 else vmax_h
            sc = ax.scatter(rec['grid_lon'], rec['grid_lat'], c=v, s=9, cmap='RdBu_r', vmin=-vm, vmax=vm, marker='s')
            ax.scatter(slon, slat, c=vals[col] * 1000, s=60, cmap='RdBu_r', vmin=-vm, vmax=vm, edgecolor='k')
            ax.plot(rec['lon'], rec['lat'], 'k*', ms=14)
            ax.set_title(f'{name}\n{comp} [mm]', fontsize=10)
            plt.colorbar(sc, ax=ax, shrink=0.7)
    fig.suptitle(f'{rec["type"]} {rec["event"]} M{rec["mag"]:.1f}: field from stacked station values (circles)', fontsize=13)
    out = f'{OUT}/field_{tag}.png'
    fig.savefig(out, dpi=70, bbox_inches='tight'); plt.close(fig)
    print('wrote', out)


if __name__ == '__main__':
    ev, typ, plane = sys.argv[1], sys.argv[2], int(sys.argv[3])
    rec = next(r for r in RECORDS if r['event'] == ev and r['type'] == typ)
    draw(rec, plane, f'{ev}_{typ}_p{plane}')
