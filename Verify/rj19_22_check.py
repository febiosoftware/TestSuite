#!/usr/bin/env python3
"""Post-processing checks for rj19 ... rj22 (separated rigid damper / joint damping).

Run FEBio on rj19.feb ... rj22.feb first (this writes rj19_rb.txt ... rj22_rb.txt), then
    python3 rj19_22_check.py [directory with the *_rb.txt files, default: .]
Only the Python standard library is used.
"""
import sys, os, math

def parse(fname, nitems):
    """Return list of (time, [row per rigid body]) from a FEBio rigid_body_data file."""
    recs=[]; t=None; rows=[]
    for line in open(fname):
        line=line.strip()
        if not line: continue
        if line.startswith('*'):
            if line.lower().startswith('*time'):
                if t is not None and rows: recs.append((t,rows))
                t=float(line.split('=')[1]); rows=[]
            continue
        # first column of every row is the rigid body (material) id
        rows.append([float(v) for v in line.replace(',',' ').split()][1:])
    if t is not None and rows: recs.append((t,rows))
    return [(t,r) for t,r in recs if len(r)==nitems]

# column order of the rigid_body_data records written by the models
COLS="x y z vx vy vz omx omy omz R11 R12 R13 R21 R22 R23 R31 R32 R33 Fx Fy Fz Mx My Mz".split()
def col(row,name): return row[COLS.index(name)]

def vec(row,a,b,c): return (col(row,a),col(row,b),col(row,c))
def cross(a,b): return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])
def add(a,b): return tuple(x+y for x,y in zip(a,b))
def sub(a,b): return tuple(x-y for x,y in zip(a,b))
def sc(a,s): return tuple(x*s for x in a)
def dot(a,b): return sum(x*y for x,y in zip(a,b))
def norm(a): return math.sqrt(dot(a,a))
def Rm(row): return [[col(row,'R11'),col(row,'R12'),col(row,'R13')],
                     [col(row,'R21'),col(row,'R22'),col(row,'R23')],
                     [col(row,'R31'),col(row,'R32'),col(row,'R33')]]
def mv(M,v): return tuple(sum(M[i][j]*v[j] for j in range(3)) for i in range(3))
def Iw(row,I0):
    """I_world * omega, and omega.I_world.omega"""
    R=Rm(row); w=vec(row,'omx','omy','omz')
    wl=tuple(sum(R[j][i]*w[j] for j in range(3)) for i in range(3))     # R^T w
    Il=tuple(I0[i]*wl[i] for i in range(3))
    L=mv(R,Il)
    return L, dot(wl,Il)

def box(dens,x0,x1,y0,y1,z0,z1):
    a,b,c=x1-x0,y1-y0,z1-z0; m=dens*a*b*c
    return dict(m=m, I0=(m/12*(b*b+c*c), m/12*(a*a+c*c), m/12*(a*a+b*b)), r0=((x0+x1)/2,(y0+y1)/2,(z0+z1)/2))

def momenta(recs, bodies):
    out=[]
    for t,rows in recs:
        P=(0,0,0); L=(0,0,0); KE=0.0
        for row,bd in zip(rows,bodies):
            v=vec(row,'vx','vy','vz'); r=vec(row,'x','y','z')
            Lspin,K2=Iw(row,bd['I0'])
            P=add(P,sc(v,bd['m']))
            L=add(L,add(sc(cross(r,v),bd['m']),Lspin))
            KE+=0.5*bd['m']*dot(v,v)+0.5*K2
        out.append((t,P,L,KE))
    return out

def attach_sep(row_a,row_b,qa0,qb0,bodyA,bodyB):
    """g = (r_B + R_B qb0) - (r_A + R_A qa0)"""
    xa=add(vec(row_a,'x','y','z'), mv(Rm(row_a),qa0))
    xb=add(vec(row_b,'x','y','z'), mv(Rm(row_b),qb0))
    return sub(xb,xa)

def report(name, ok, msg):
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {msg}")
    return ok

# Angular momentum: the rigid-body time integrator does not conserve it exactly. Measured for rj20 at
# dt = 0.01: drift 5.8e-3 (damper on), 1.2e-3 (damper off); with dt = 0.005 the damper-on drift halves
# (2.9e-3), i.e. first-order discretization error. Without the compensating couple g x F the drift is
# O(1), so ltol = 1e-2 still separates the two cases by about two orders of magnitude.
def check_conservation(name, fname, bodies, energy_fn=None, ltol=1e-2, ptol=1e-8, etol=1e-3):
    recs=parse(fname,2)
    if len(recs)<2: return report(name,False,f"no data in {fname}")
    m=momenta(recs,bodies)
    t0,P0,L0,K0=m[0]
    E=[]
    for (t,P,L,K),(tt,rows) in zip(m,recs):
        E.append(K+(energy_fn(rows) if energy_fn else 0.0))
    # the first record (t=0) may hold the initial state; momentum scale for relative errors
    pscale=max(norm(P0),1e-12); lscale=max(norm(L0),1e-12)
    dP=max(norm(sub(P,P0)) for _,P,_,_ in m)/pscale
    dL=max(norm(sub(L,L0)) for _,_,L,_ in m)/lscale
    rise=max(E[i+1]-E[i] for i in range(len(E)-1))/abs(E[0])
    drop=(E[0]-E[-1])/abs(E[0])
    ok=(dP<ptol) and (dL<ltol) and (rise<etol)
    return report(name,ok,f"|dP|/|P0|={dP:.2e} (<{ptol:g})  |dL|/|L0|={dL:.2e} (<{ltol:g})  "
                         f"max energy rise/E0={rise:.2e} (<{etol:g})  total energy dissipated/E0={drop:.3f}  [|P0|={pscale:.3g} |L0|={lscale:.3g}]")

def main():
    d=sys.argv[1] if len(sys.argv)>1 else '.'
    res=[]
    # ---- rj19: common rigid motion -> no damper reaction at all
    f=os.path.join(d,'rj19_rb.txt')
    if os.path.exists(f):
        recs=parse(f,2); mx=0.0
        for t,rows in recs:
            for row in rows:
                mx=max(mx,max(abs(col(row,n)) for n in ('Fx','Fy','Fz','Mx','My','Mz')))
        res.append(report('rj19',len(recs)>1 and mx<1e-6,f"max |reaction force/moment| = {mx:.2e} (<1e-6), {len(recs)} records"))
    else: print('skip  rj19 (no',f,')')
    # ---- rj20: free bodies, separated damper
    A=box(2,-1,1,-0.5,0.5,-0.25,0.25); B=box(1.5,2.5,3.5,0,2,0,1)
    f=os.path.join(d,'rj20_rb.txt')
    if os.path.exists(f): res.append(check_conservation('rj20',f,[A,B]))
    else: print('skip  rj20 (no',f,')')
    # ---- rj21: free bodies, prismatic joint with damping only
    A=box(1,-1,1,-1,1,-0.5,0.5); B=box(1,-0.5,0.5,-0.5,0.5,1,3)
    f=os.path.join(d,'rj21_rb.txt')
    if os.path.exists(f): res.append(check_conservation('rj21',f,[A,B]))
    else: print('skip  rj21 (no',f,')')
    # ---- rj22: free bodies, compliant revolute joint with damping; E = KE + 0.5*eps*|g|^2
    A=box(1,-1,1,-1,1,-0.5,0.5); B=box(1.5,1.5,3.5,-0.5,0.5,-0.5,0.5)
    q0=(1.25,0,0); eps=20.0
    qa0=sub(q0,A['r0']); qb0=sub(q0,B['r0'])
    def pot(rows):
        g=attach_sep(rows[0],rows[1],qa0,qb0,A,B); return 0.5*eps*dot(g,g)
    f=os.path.join(d,'rj22_rb.txt')
    if os.path.exists(f): res.append(check_conservation('rj22',f,[A,B],energy_fn=pot,ltol=5e-3))  # old code: 1.25e-2, new code: 2.2e-3 (g is small in a revolute joint)
    else: print('skip  rj22 (no',f,')')
    sys.exit(0 if res and all(res) else 1)

if __name__=='__main__': main()
