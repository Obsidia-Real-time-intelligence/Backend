/**
 * Jupiter Perps Execution Service
 *
 * Thin HTTP server that our Python bot calls to execute trades on Jupiter Perpetuals.
 * Python sends signal → this service builds + signs + submits Solana transaction.
 *
 * Endpoints:
 *   POST /open   - Open a position (long or short)
 *   POST /close  - Close a position
 *   GET  /position - Get current position
 *   GET  /health - Health check
 */

import express from "express";
import { BN, Program } from "@coral-xyz/anchor";
import {
  Connection,
  Keypair,
  PublicKey,
  TransactionMessage,
  VersionedTransaction,
  ComputeBudgetProgram,
  SystemProgram,
  TransactionInstruction,
  sendAndConfirmTransaction,
} from "@solana/web3.js";
import {
  createAssociatedTokenAccountIdempotentInstruction,
  createCloseAccountInstruction,
  createSyncNativeInstruction,
  getAssociatedTokenAddressSync,
  NATIVE_MINT,
} from "@solana/spl-token";
import bs58 from "bs58";
import dotenv from "dotenv";

import {
  JUPITER_PERPETUALS_PROGRAM,
  JUPITER_PERPETUALS_PROGRAM_ID,
  JLP_POOL_ACCOUNT_PUBKEY,
  CUSTODY_PUBKEY,
  USDC_DECIMALS,
  RPC_CONNECTION,
} from "./constants";
import { generatePositionPda, generatePositionRequestPda } from "./generate-position-and-position-request-pda";
import type { CustodyAccount } from "./types";

dotenv.config({ path: "../.env" });

const app = express();
app.use(express.json());

// Load wallet from env
const PRIVATE_KEY = process.env.SOLANA_PRIVATE_KEY;
let wallet: Keypair;

if (PRIVATE_KEY) {
  wallet = Keypair.fromSecretKey(bs58.decode(PRIVATE_KEY));
  console.log(`Wallet loaded: ${wallet.publicKey.toBase58()}`);
} else {
  console.warn("SOLANA_PRIVATE_KEY not set — running in READ-ONLY mode (can check positions but not trade)");
  wallet = Keypair.generate(); // dummy for position queries
}

const USDC_MINT = new PublicKey("EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v");
const SOL_CUSTODY = new PublicKey(CUSTODY_PUBKEY.SOL);
const USDC_CUSTODY = new PublicKey(CUSTODY_PUBKEY.USDC);

// Helper: Fetch custody account data
async function fetchCustody(pubkey: PublicKey): Promise<CustodyAccount> {
  const data = await JUPITER_PERPETUALS_PROGRAM.account.custody.fetch(pubkey);
  return { publicKey: pubkey, account: data } as CustodyAccount;
}

// POST /open — Open a position
app.post("/open", async (req, res) => {
  try {
    const { side, collateral_usdc, size_usd, price_slippage_pct } = req.body;

    if (!side || !collateral_usdc || !size_usd) {
      return res.status(400).json({ error: "Missing: side, collateral_usdc, size_usd" });
    }

    const positionSide = side === "short" ? "short" : "long";
    const custody = await fetchCustody(SOL_CUSTODY);
    const collateralCustody = await fetchCustody(USDC_CUSTODY);

    // For shorts: collateral is USDC, custody is SOL
    // For longs with USDC collateral: same setup
    const inputMint = USDC_MINT;

    // Generate position PDA
    const { position: positionPubkey } = generatePositionPda({
      custody: SOL_CUSTODY,
      collateralCustody: USDC_CUSTODY,
      walletAddress: wallet.publicKey,
      side: positionSide,
    });

    // Generate position request PDA
    const { positionRequest, counter } = generatePositionRequestPda({
      positionPubkey,
      requestChange: "increase",
    });

    const positionRequestAta = getAssociatedTokenAddressSync(inputMint, positionRequest, true);
    const fundingAccount = getAssociatedTokenAddressSync(inputMint, wallet.publicKey);

    // Scale values: USDC has 6 decimals, USD values use 6 decimals in the program
    const collateralTokenDelta = new BN(Math.floor(collateral_usdc * 10 ** USDC_DECIMALS));
    const sizeUsdDelta = new BN(Math.floor(size_usd * 10 ** USDC_DECIMALS));

    // Price slippage: default 1% = 100 BPS, scaled to USD with 6 decimals
    const slippagePct = price_slippage_pct || 1.0;
    // Use a large slippage value to avoid rejection (keeper handles actual execution)
    const priceSlippage = new BN(Math.floor(1000 * 10 ** USDC_DECIMALS));

    const preInstructions: TransactionInstruction[] = [];

    const increaseIx = await JUPITER_PERPETUALS_PROGRAM.methods
      .createIncreasePositionMarketRequest({
        counter,
        collateralTokenDelta,
        jupiterMinimumOut: null,
        priceSlippage,
        side: positionSide === "long" ? { long: {} } : { short: {} },
        sizeUsdDelta,
      })
      .accounts({
        custody: SOL_CUSTODY,
        collateralCustody: USDC_CUSTODY,
        fundingAccount,
        inputMint,
        owner: wallet.publicKey,
        perpetuals: PublicKey.findProgramAddressSync(
          [Buffer.from("perpetuals")],
          JUPITER_PERPETUALS_PROGRAM_ID,
        )[0],
        pool: JLP_POOL_ACCOUNT_PUBKEY,
        position: positionPubkey,
        positionRequest,
        positionRequestAta,
        referral: null,
      })
      .instruction();

    const instructions = [
      ComputeBudgetProgram.setComputeUnitPrice({ microLamports: 100_000 }),
      ComputeBudgetProgram.setComputeUnitLimit({ units: 1_400_000 }),
      ...preInstructions,
      increaseIx,
    ];

    const recentBlockhash = (await RPC_CONNECTION.getLatestBlockhash()).blockhash;

    const txMessage = new TransactionMessage({
      payerKey: wallet.publicKey,
      recentBlockhash,
      instructions,
    }).compileToV0Message();

    const tx = new VersionedTransaction(txMessage);
    tx.sign([wallet]);

    const sig = await RPC_CONNECTION.sendTransaction(tx, {
      skipPreflight: false,
      maxRetries: 3,
    });

    console.log(`OPEN ${positionSide.toUpperCase()}: ${sig}`);

    res.json({
      success: true,
      signature: sig,
      side: positionSide,
      collateral_usdc,
      size_usd,
      position_pubkey: positionPubkey.toBase58(),
    });
  } catch (err: any) {
    console.error("Open position failed:", err.message || err);
    res.status(500).json({ error: err.message || "Open failed" });
  }
});

// POST /close — Close a position
app.post("/close", async (req, res) => {
  try {
    const { side } = req.body;
    const positionSide = side === "short" ? "short" : "long";

    // Find position PDA
    const { position: positionPubkey } = generatePositionPda({
      custody: SOL_CUSTODY,
      collateralCustody: USDC_CUSTODY,
      walletAddress: wallet.publicKey,
      side: positionSide,
    });

    // Check if position exists
    const positionData = await JUPITER_PERPETUALS_PROGRAM.account.position.fetch(positionPubkey);
    if (!positionData.sizeUsd.gtn(0)) {
      return res.status(400).json({ error: "No open position" });
    }

    const { positionRequest, counter } = generatePositionRequestPda({
      positionPubkey,
      requestChange: "decrease",
    });

    // Receive USDC when closing
    const desiredMint = USDC_MINT;
    const receivingAccount = getAssociatedTokenAddressSync(desiredMint, wallet.publicKey, true);

    const decreaseIx = await JUPITER_PERPETUALS_PROGRAM.methods
      .createDecreasePositionMarketRequest({
        collateralUsdDelta: new BN(0),
        sizeUsdDelta: new BN(0),
        priceSlippage: new BN(1000 * 10 ** USDC_DECIMALS),
        jupiterMinimumOut: null,
        counter,
        entirePosition: true,
      })
      .accounts({
        owner: wallet.publicKey,
        receivingAccount,
        perpetuals: PublicKey.findProgramAddressSync(
          [Buffer.from("perpetuals")],
          JUPITER_PERPETUALS_PROGRAM_ID,
        )[0],
        pool: JLP_POOL_ACCOUNT_PUBKEY,
        position: positionPubkey,
        positionRequest,
        positionRequestAta: getAssociatedTokenAddressSync(desiredMint, positionRequest, true),
        custody: positionData.custody,
        collateralCustody: positionData.collateralCustody,
        desiredMint,
        referral: null,
      })
      .instruction();

    const instructions = [
      ComputeBudgetProgram.setComputeUnitPrice({ microLamports: 100_000 }),
      ComputeBudgetProgram.setComputeUnitLimit({ units: 1_400_000 }),
      decreaseIx,
    ];

    const recentBlockhash = (await RPC_CONNECTION.getLatestBlockhash()).blockhash;
    const txMessage = new TransactionMessage({
      payerKey: wallet.publicKey,
      recentBlockhash,
      instructions,
    }).compileToV0Message();

    const tx = new VersionedTransaction(txMessage);
    tx.sign([wallet]);

    const sig = await RPC_CONNECTION.sendTransaction(tx, {
      skipPreflight: false,
      maxRetries: 3,
    });

    console.log(`CLOSE ${positionSide.toUpperCase()}: ${sig}`);

    res.json({
      success: true,
      signature: sig,
      side: positionSide,
    });
  } catch (err: any) {
    console.error("Close position failed:", err.message || err);
    res.status(500).json({ error: err.message || "Close failed" });
  }
});

// GET /position — Get current position
app.get("/position", async (req, res) => {
  try {
    const results: any[] = [];

    for (const side of ["long", "short"] as const) {
      const { position: positionPubkey } = generatePositionPda({
        custody: SOL_CUSTODY,
        collateralCustody: USDC_CUSTODY,
        walletAddress: wallet.publicKey,
        side,
      });

      try {
        const pos = await JUPITER_PERPETUALS_PROGRAM.account.position.fetch(positionPubkey);
        if (pos.sizeUsd.gtn(0)) {
          results.push({
            side,
            size_usd: pos.sizeUsd.toNumber() / 10 ** USDC_DECIMALS,
            collateral_usd: pos.collateralUsd.toNumber() / 10 ** USDC_DECIMALS,
            entry_price: pos.entryPrice.toNumber() / 10 ** USDC_DECIMALS,
            leverage: pos.sizeUsd.toNumber() / pos.collateralUsd.toNumber(),
            pubkey: positionPubkey.toBase58(),
          });
        }
      } catch {
        // Position account doesn't exist = no position
      }
    }

    res.json({ positions: results });
  } catch (err: any) {
    res.status(500).json({ error: err.message });
  }
});

// GET /health
app.get("/health", (req, res) => {
  res.json({
    status: "ok",
    wallet: wallet.publicKey.toBase58(),
    program: JUPITER_PERPETUALS_PROGRAM_ID.toBase58(),
  });
});

const PORT = process.env.JUP_SERVICE_PORT || 3456;
app.listen(PORT, () => {
  console.log(`Jupiter Perps service running on http://localhost:${PORT}`);
  console.log(`Program: ${JUPITER_PERPETUALS_PROGRAM_ID.toBase58()}`);
});
