import { Button } from "@/components/ui/button"
import { ButtonLoading } from "@/components/ui/button-loading"
import { Form, FormControl, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Separator } from "@/components/ui/separator"
import { SheetClose } from "@/components/ui/sheet"
import { useToast } from "@/components/ui/use-toast"
import { NAME_REGEX } from "@/constants/vendorFormRegex"
import { findVendorsByPan, promotableVendor, vendorNamesLabel } from "./utils/vendorDuplicates"
import {
  DEFAULT_TDS_RATE,
  isIndividualHufPan,
  refineTdsRateAgainstPan,
  tdsRateOnPanChange,
  vendorTaxIdSchemas,
} from "./utils/vendorTaxIds"
import { VendorTdsRateHint } from "./components/VendorTdsRateHint"
import { VendorMsmeFields } from "./components/VendorMsmeFields"
import { msmeValuesToSave, refineMsmePair, vendorMsmeSchemas } from "./utils/msme"
import { Vendors } from "@/types/NirmaanStack/Vendors"
import type { PayeeSummary } from "@/types/NirmaanStack/Payee"
import { VendorPayeeSection } from "@/components/payees/VendorPayeeSection"
import { useVendorPayeeChoice } from "@/components/payees/useVendorPayeeChoice"
import { zodResolver } from "@hookform/resolvers/zod"
import { useSWRConfig } from "frappe-react-sdk"
import { usePincodeData, useExistingVendors } from './data/useVendorQueries'
import { useCreateVendorAndAddress } from './data/useVendorMutations'
import { ListChecks, ListRestart } from "lucide-react"
import { useCallback, useEffect, useState } from "react"
import { flushSync } from "react-dom"
import { useForm } from "react-hook-form"
import { useNavigate } from "react-router-dom"
import * as z from "zod"


/** `create_vendor_and_address`'s reply. 409: the bank details belong to `duplicate` already. */
type CreateVendorReply =
  | { status: 200; message: string; payee: string }
  | { status: 409; error: string; duplicate: PayeeSummary }
  | { status: 400; error: string };

// Bank details are MANDATORY at creation, and they are the vendor's Payee (spec #1420, ADR-0033): a
// Payee already on record or new details, held by `useVendorPayeeChoice`, outside this schema.
// Duplicates are the server's call (`services/payees/`), not a rule on this form.
const getVendorFormSchema = (
  service: boolean,
  existingVendors: Vendors[] | undefined,
  pincode_data: any,
  promotion: { accepted: string | null },
) => {
  return z.object({
      vendor_contact_person_name: z
          .string({
            required_error: "Must provide Contact Person Name"
        }).min(3, {
            message: "Must be at least 3 characters.",
        }).regex(NAME_REGEX, {
            message: "Contact Person Name must not contain numbers.",
        }),
      vendor_name: z
          .string({
              required_error: "Must provide Vendor Name"
          })
          .min(3, {
              message: "Must be at least 3 characters.",
          }),
      vendor_nickname: z
          .string()
          .max(30, {
              message: "Must not exceed 30 characters.",
          })
          .optional(),
      address_line_1: z
          .string({
              required_error: "Address Line 1 Required"
          }).min(1, {
              message: "Address Line 1 Required"
          }),
      address_line_2: z.string().optional(),
      vendor_city: z
          .string({
              required_error: "Must Provide City"
          }),
      vendor_state: z
          .string({
              required_error: "Must Provide State"
          }),
      pin: z
          .string({
              required_error: "Must provide pincode"
          })
          .max(6, { message: "Pincode must be of 6 digits" })
          .min(6, { message: "Pincode must be of 6 digits" }).refine((pin) => {
            if (!pin || pin.length !== 6) {
              return true;
            }
            if (pincode_data) {
              return true;
            }
            return false;
          }, {
            message: "Invalid Pincode",
          }),
      vendor_email: z
          .string()
          .email()
          .optional(),
      vendor_mobile: z
          .string({
              required_error: "Must provide contact number"
          })
          .max(10, { message: "Mobile number must be of 10 digits" })
          .min(10, { message: "Mobile number must be of 10 digits" }),
      // Optional alternate number; the empty-string branch keeps a cleared
      // input from blocking submit.
      vendor_alt_mobile: z
          .string()
          .max(10, { message: "Alternate mobile number must be of 10 digits" })
          .min(10, { message: "Alternate mobile number must be of 10 digits" })
          .optional()
          .or(z.literal("")),
      // vendor_gst: z
      //     .string({
      //         required_error: "Vendor GST Required"
      //     })
      //     .min(1, {
      //         message: "Vendor GST Required"
      //     })
      //     .regex(/^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}[Z]{1}[0-9A-Z]{1}$/, {
      //         message: "Invalid GST format. Example: 22AAAAA0000A1Z5"
      //     }),
      // GST required unless Service; PAN required for every vendor.
      // An Expense Vendor's GST passes once its promotion is accepted (#1821).
      ...vendorTaxIdSchemas(existingVendors, service, promotion),
      // MSME (Udyam) details: optional, but ID and certificate come together (refineMsmePair).
      ...vendorMsmeSchemas,
      // `coerce` because an <Input type="number"> hands back a string. Without it
      // every submit fails a zod number check on a field the user never touched.
      // ⚠️ A BLANK MUST NOT REACH `z.coerce.number()` -- `Number("")` is 0, so an
      // empty box would silently save as "0% TDS" instead of failing. Map blank to
      // NaN so it reports as a missing value. This pairs with the input sending the
      // raw string (never `undefined`) -- see the onChange note below.
      tds_deduction_percentage: z.preprocess(
          (v) => (typeof v === "string" && v.trim() === "" ? NaN : v),
          z.coerce
              .number({ invalid_type_error: "Enter a TDS percentage." })
              .min(0, { message: "TDS % cannot be negative." })
              .max(100, { message: "TDS % cannot exceed 100." })
      ),
    // An Individual / HUF PAN must be at 1%; the server applies the same rule on save
    // (services/vendor_tds.py).
    }).superRefine(refineTdsRateAgainstPan).superRefine(refineMsmePair);
};

type VendorFormValues = z.infer<ReturnType<typeof getVendorFormSchema>>;

interface NewVendorProps {
  navigation?: boolean;
  service?: boolean;
}

export const NewVendor : React.FC<NewVendorProps> = ({ navigation = true, service = false }) => {

    const navigate = useNavigate()
    const [vendorType, setVendorType] = useState<string | null>(null)
    const [pincode, setPincode] = useState<string>("")

    const { data: pincode_data } = usePincodeData(pincode)
    const { data: existingVendors } = useExistingVendors();
    const payeeChoice = useVendorPayeeChoice()

    // The Expense Vendor whose promotion the user accepted (#1821): Submit saves onto it, keeping its ID.
    const [promotion, setPromotion] = useState<string | null>(null)

    const VendorFormSchema = getVendorFormSchema(vendorType === "Service", existingVendors, pincode_data, { accepted: promotion })
    const form = useForm<VendorFormValues>({
        resolver: zodResolver(VendorFormSchema),
        // Every other field starts blank; this one is the sole seeded default. It holds
        // 2% until an Individual / HUF PAN is typed, which locks it at 1% (the PAN's onChange).
        defaultValues: { tds_deduction_percentage: 2 },
        mode: 'all',
        reValidateMode: 'onChange',
    })

    // An Expense Vendor holding the typed GST is offered for promotion; an accepted one is promoted
    // only while the GST is still its own.
    const watchedGst = form.watch("vendor_gst")
    const offeredVendor = promotableVendor(existingVendors, watchedGst)
    const promotingVendor = offeredVendor && offeredVendor.name === promotion ? offeredVendor : undefined

    // The GST's message depends on the accepted promotion: render with the new schema at once (`flushSync`, so the
    // form's resolver has it), then check the GST again.
    const changePromotion = (next: string | null) => {
        flushSync(() => setPromotion(next))
        if (form.getValues("vendor_gst")) form.trigger("vendor_gst")
    }

    const acceptPromotion = (vendor: Vendors) => {
        changePromotion(vendor.name)
        // The bill's supplier name and the GSTIN's PAN start the form; the user may change them.
        if (!form.getValues("vendor_name") && vendor.vendor_name) form.setValue("vendor_name", vendor.vendor_name, { shouldValidate: true })
        if (!form.getValues("vendor_pan") && vendor.vendor_pan) form.setValue("vendor_pan", vendor.vendor_pan, { shouldValidate: true })
    }

    useEffect(() => {
        if (service) {
            setVendorType("Service")
        } else {
            setVendorType("Material")
        }
    }, [service])

    const { mutate } = useSWRConfig()
    const { toast } = useToast()
    const { call: createVendorAndAddress, loading: createVendorAndAddressLoading } = useCreateVendorAndAddress()

    const closewindow = useCallback(() => {
        const button = document.getElementById('sheetClose');
        button?.click();
    }, []);

    const resetForm = () => {
        form.reset({
            vendor_contact_person_name: undefined,
            vendor_name: undefined,
            vendor_nickname: undefined,
            address_line_1: undefined,
            address_line_2: undefined,
            vendor_city: undefined,
            vendor_state: undefined,
            pin: undefined,
            vendor_email: undefined,
            vendor_mobile: undefined,
            vendor_alt_mobile: undefined,
            vendor_gst: undefined,
            vendor_pan: undefined,
            // NOT `undefined` like its neighbours -- "Reset" must return this to
            // the standard rate, the same state a freshly-opened form is in.
            tds_deduction_percentage: 2,
            msme_id: "",
            msme_attachment: "",
            autofill_all_entities_json: null,
        });
        form.clearErrors();
        payeeChoice.reset();
        setPromotion(null);
        document.getElementById("vendorShopName")?.focus()
    }

    const debouncedFetch = useCallback(
        (value: string) => {
            if (value.length >= 6) {
                setPincode(value)
            } else {
                setPincode("")
            }
        }, [setPincode, pincode]
    )

    useEffect(() => {
        if (pincode.length >= 6 && !pincode_data) {
            form.setValue("vendor_city", "")
            form.setValue("vendor_state", "")
        } else {
            form.setValue("vendor_city", pincode_data?.city || "")
            form.setValue("vendor_state", pincode_data?.state || "")
        }
    }, [pincode, pincode_data])


    const handlePincodeChange = useCallback((event: React.ChangeEvent<HTMLInputElement>) => {
        const value = event.target.value
        debouncedFetch(value)
    }, [debouncedFetch])

    const onSubmit = useCallback(
        async (values: VendorFormValues) => {

        try {
            if (values.vendor_city === "Not Found" || values.vendor_state === "Not Found") {
                toast({
                    title: "Error!",
                    description: "City and State are 'Note Found', Please Enter a Valid Pincode",
                    variant: "destructive"
                });
                return
            }

            // The vendor's Payee: one on record, or new bank details complete, looked
            // up and not already a Payee.
            if (payeeChoice.problem) {
                toast({
                    title: "Bank details",
                    description: payeeChoice.problem,
                    variant: "destructive"
                });
                return
            }

            // No categories: a new vendor starts empty and the daily job
            // (tasks/vendor_category_sync.py) fills them in from its POs and Work Orders.
            const response: { message: CreateVendorReply } = await createVendorAndAddress({
                values: { ...values, ...msmeValuesToSave(values) },
                vendorType: vendorType,
                service: service,
                ...payeeChoice.answer(),
                // Only while the typed GST is still the accepted Expense Vendor's.
                ...(promotingVendor ? { promote: promotingVendor.name } : {}),
              });

                if (response.message.status === 409) {
                  // A Payee already holds these details (the pre-check missed it):
                  // show it in the bank section, which offers it instead.
                  payeeChoice.payeeForm.setDuplicate(response.message.duplicate);
                  toast({
                    title: 'Failed!',
                    description: response.message.error,
                    variant: 'destructive',
                  });
                } else if (response.message.status === 200) {
                if (service) {
                  await mutate('Service Vendors');
                } else {
                  await mutate('Material Vendors');
                }
      
                    toast({
                        title: 'Success!',
                        description: response.message.message,
                  variant: 'success',
                });
      
                if (navigation) {
                  navigate('/vendors');
                } else if (closewindow) {
                  closewindow();
                }
              } else if (response.message.status === 400) {
                toast({
                  title: 'Failed!',
                  description: response.message.error,
                  variant: 'destructive',
                });
              }
        } catch (error) {
            // if (error?.exc_type === "VendorGSTExistError") {
            //     toast({
            //         title: "Duplicate Value Error!",
            //         description: `Vendor with this GST already exists!`,
            //         variant: "destructive"
            //     });
            // } else {
            //     toast({
            //         title: "Failed!",
            //         description: `${error?.exception}`,
            //         variant: "destructive"
            //     });
            // }

            toast({
                 title: "Failed!",
                 description: "Failed to Create a New Vendor",
                 variant: "destructive"
             });

            console.error("Submit Error", error);
        }
    }, [createVendorAndAddress, navigation, mutate, vendorType, service, payeeChoice, promotingVendor ]);

    const watchedPan = form.watch("vendor_pan");
    const tdsLocked = isIndividualHufPan(watchedPan);
    // A PAN another vendor already holds is allowed — warn, never block.
    const samePanVendors = findVendorsByPan(existingVendors, watchedPan);


    return (
        <>
            <div className={`flex-1 space-x-2 ${navigation ? "flex-1 md:space-y-4" : ""} `}>
                {navigation && (
                    <p className="text-muted-foreground max-md:ml-4 ml-8">
                        Fill all the marked fields to create a new Vendor
                    </p>
                )}

                <div className="flex flex-col items-start mt-2 px-6 max-md:px-2 space-y-2">
                    <Label htmlFor="vendorType">Vendor_Type<sup className="text-sm text-red-600">*</sup></Label>
                    <Select value={vendorType} onValueChange={(value) => {
                        setVendorType(value)
                        form.clearErrors(["vendor_gst", "vendor_pan"])
                    }} defaultValue={service ? "Service" : "Material"}>
                        <SelectTrigger className="">
                            <SelectValue className="text-gray-200" placeholder="Select Vendor Type" />
                        </SelectTrigger>
                        <SelectContent>
                            <SelectItem value="Material">Material</SelectItem>
                            <SelectItem value="Service">Service</SelectItem>
                            <SelectItem value="Material & Service">Material & Service</SelectItem>
                        </SelectContent>
                    </Select>
                </div>
                {vendorType && (
                    <>
                        <Separator className="my-6 max-md:my-2" />
                        <Form {...form}>
                            <form onSubmit={(event) => {
                                event.stopPropagation();
                                return form.handleSubmit(onSubmit)(event);
                            }} className="space-y-8 px-6 max-md:px-2">
                                <FormField
                                    control={form.control}
                                    name="vendor_name"
                                    render={({ field }) => (
                                        <FormItem>
                                            <FormLabel className="flex">Vendor Shop Name<sup className="text-sm text-red-600">*</sup></FormLabel>
                                            <FormControl>
                                                <Input id="vendorShopName" placeholder="enter shop name..." {...field}
                                                    onChange={(e) => field.onChange(e.target.value === "" ? undefined : e.target.value)}
                                                 />
                                            </FormControl>
                                            <FormMessage />
                                        </FormItem>

                                    )}
                                />
                                <FormField
                                    control={form.control}
                                    name="vendor_nickname"
                                    render={({ field }) => (
                                        <FormItem>
                                            <FormLabel className="flex">Nickname</FormLabel>
                                            <FormControl>
                                                <Input placeholder="Short, memorable name (e.g. Nirmaan, ABC Steel)" {...field}
                                                    onChange={(e) => field.onChange(e.target.value === "" ? undefined : e.target.value)}
                                                 />
                                            </FormControl>
                                            <FormMessage />
                                        </FormItem>
                                    )}
                                />
                                <FormField
                                    control={form.control}
                                    name="vendor_contact_person_name"
                                    render={({ field }) => (
                                        <FormItem>
                                            <FormLabel>Vendor Contact Person Name<sup className="text-sm text-red-600">*</sup></FormLabel>
                                            <FormControl>
                                                <Input placeholder="enter person name..." {...field} />
                                            </FormControl>
                                            <FormMessage />
                                        </FormItem>

                                    )}
                                />

                                <FormField
                                    control={form.control}
                                    name="vendor_gst"
                                    render={({ field }) => (
                                        <FormItem>
                                            <FormLabel className="flex">GST Number {vendorType !== "Service" && <sup className="text-sm text-red-600">*</sup>}</FormLabel>
                                            <FormControl>
                                                <Input placeholder="enter gst..."
                                                 {...field}
                                                onChange={(e) => field.onChange(e.target.value === "" ? undefined : e.target.value)}
                                                 />
                                            </FormControl>
                                            <FormMessage />
                                        </FormItem>
                                    )}
                                />
                                {offeredVendor && (
                                    <div
                                        data-testid="promote-expense-vendor"
                                        className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 space-y-2"
                                    >
                                        {promotingVendor ? (
                                            <>
                                                <p>
                                                    Promoting the Expense Vendor <span className="font-semibold">{offeredVendor.vendor_name}</span> ({offeredVendor.name}).
                                                    Submit makes it a {vendorType} Vendor with this form's details. It keeps its ID, and its bills stay linked.
                                                </p>
                                                <Button type="button" variant="outline" size="sm" onClick={() => changePromotion(null)}>
                                                    Don't promote
                                                </Button>
                                            </>
                                        ) : (
                                            <>
                                                <p>
                                                    This GST belongs to the Expense Vendor <span className="font-semibold">{offeredVendor.vendor_name}</span> ({offeredVendor.name}),
                                                    made from its bills. Promote it to add it as a Vendor: the same record and ID, with the type, address, contact and bank you enter here.
                                                </p>
                                                <Button type="button" size="sm" onClick={() => acceptPromotion(offeredVendor)}>
                                                    Promote this Expense Vendor
                                                </Button>
                                            </>
                                        )}
                                    </div>
                                )}
                                <FormField
                                    control={form.control}
                                    name="vendor_pan"
                                    render={({ field }) => (
                                        <FormItem>
                                            <FormLabel className="flex">PAN Number <sup className="text-sm text-red-600">*</sup></FormLabel>
                                            <FormControl>
                                                <Input placeholder="enter pan..."
                                                 {...field}
                                                onChange={(e) => {
                                                    const pan = e.target.value === "" ? undefined : e.target.value
                                                    const prevPan = form.getValues("vendor_pan")
                                                    field.onChange(pan)
                                                    // An Individual / HUF PAN fixes the TDS rate at 1%; moving off one puts the 2% default back.
                                                    const rate = tdsRateOnPanChange(prevPan, pan, form.getValues("tds_deduction_percentage"), DEFAULT_TDS_RATE)
                                                    if (rate !== null) form.setValue("tds_deduction_percentage", rate, { shouldValidate: true })
                                                }}
                                                 />
                                            </FormControl>                                            <FormMessage />
                                        </FormItem>
                                    )}
                                />
                                {samePanVendors.length > 0 && (
                                    <p className="text-xs text-amber-700">
                                        PAN already used by {vendorNamesLabel(samePanVendors)}. You can still save.
                                    </p>
                                )}
                                <FormField
                                    control={form.control}
                                    name="tds_deduction_percentage"
                                    render={({ field }) => (
                                        <FormItem>
                                            <FormLabel className="flex">TDS Deduction Percentage<sup className="text-sm text-red-600">*</sup></FormLabel>
                                            <FormControl>
                                                <Input
                                                    type="number"
                                                    // `any`, NOT a fixed step. `step="0.01"` made the
                                                    // spinner arrows crawl 2 -> 2.01 -> 2.02, which is
                                                    // useless for a rate that moves in whole points.
                                                    // With `any` the arrows move by 1 (1, 2, 3...) and a
                                                    // typed decimal like 2.5 is still accepted.
                                                    step="any"
                                                    min={0}
                                                    max={100}
                                                    placeholder="2"
                                                    {...field}
                                                    // Locked at 1% for an Individual / HUF PAN (vendorTaxIds.ts).
                                                    readOnly={tdsLocked}
                                                    className={tdsLocked ? "bg-muted cursor-not-allowed" : undefined}
                                                    // `??` (not `||`) so a deliberate 0% renders as "0".
                                                    value={field.value ?? ""}
                                                    // ⚠️ ALWAYS the raw string -- NEVER `undefined` on a
                                                    // cleared box, the way the fields around this one do
                                                    // it. RHF resolves a field as
                                                    // `get(_formValues, name, get(_defaultValues, name))`
                                                    // and `get` returns the DEFAULT whenever the stored
                                                    // value is `undefined` -- so clearing this box wrote
                                                    // `undefined` and read back as the default 2, snapping
                                                    // the input to 2 mid-keystroke and making it
                                                    // impossible to type anything else. The neighbours are
                                                    // safe only because none of them has a default.
                                                    onChange={(e) => field.onChange(e.target.value)}
                                                />
                                            </FormControl>
                                            <VendorTdsRateHint pan={watchedPan} />
                                            <FormMessage />
                                        </FormItem>
                                    )}
                                />
                                <VendorMsmeFields />
                                <p className="text-sky-600 font-semibold pb-2">Vendor Address Details</p>
                                <FormField
                                    control={form.control}
                                    name="address_line_1"
                                    render={({ field }) => (
                                        <FormItem>
                                            <FormLabel className="flex">Address Line 1<sup className="text-sm text-red-600">*</sup></FormLabel>
                                            <FormControl>
                                                <Input placeholder="Building name, floor" {...field}
                                                    onChange={(e) => field.onChange(e.target.value === "" ? undefined : e.target.value)}
                                                 />
                                            </FormControl>
                                            <FormMessage />
                                        </FormItem>
                                    )}
                                />
                                <FormField
                                    control={form.control}
                                    name="address_line_2"
                                    render={({ field }) => (
                                        <FormItem>

                                            <FormLabel className="flex">Address Line 2</FormLabel>
                                            <FormControl>
                                                <Input placeholder="Street name, area, landmark" {...field}
                                                onChange={(e) => field.onChange(e.target.value === "" ? undefined : e.target.value)}
                                                 />
                                            </FormControl>
                                            <FormMessage />
                                        </FormItem>
                                    )}
                                />
                                <FormField
                                    control={form.control}
                                    name="vendor_city"
                                    render={({ field }) => (
                                        <FormItem>
                                            <FormLabel className="flex">City<sup className="text-sm text-red-600">*</sup></FormLabel>
                                            <FormControl>
                                                <Input placeholder={pincode_data?.city ? pincode_data?.city : "City"} disabled={true} {...field} />
                                            </FormControl>
                                            <FormMessage />
                                        </FormItem>
                                    )}
                                />
                                <FormField
                                    control={form.control}
                                    name="vendor_state"
                                    render={({ field }) => (
                                        <FormItem>
                                            <FormLabel className="flex">State<sup className="text-sm text-red-600">*</sup></FormLabel>
                                            <FormControl>
                                                <Input placeholder={pincode_data?.state ? pincode_data?.state : "State"} disabled={true} {...field} />
                                            </FormControl>
                                            <FormMessage />
                                        </FormItem>

                                    )}
                                />
                                <FormField
                                    control={form.control}
                                    name="pin"
                                    render={({ field }) => (
                                        <FormItem>
                                            <FormLabel className="flex">Pin Code<sup className="text-sm text-red-600">*</sup></FormLabel>
                                            <FormControl>
                                                <Input
                                                    type="number"
                                                    placeholder="6 digit PIN"
                                                    {...field}
                                                    onChange={(e) => {
                                                        handlePincodeChange(e)
                                                        field.onChange(e.target.value === "" ? undefined : e)
                                                    }}
                                                />
                                            </FormControl>
                                            <FormMessage />
                                        </FormItem>
                                    )}
                                />
                                <FormField
                                    control={form.control}
                                    name="vendor_mobile"
                                    render={({ field }) => (
                                        <FormItem>
                                            <FormLabel className="flex">Phone<sup className="text-sm text-red-600">*</sup></FormLabel>
                                            <FormControl>
                                                <Input type="number" placeholder="Contact No" {...field}
                                                    onChange={(e) => field.onChange(e.target.value === "" ? undefined : e.target.value)}
                                                 />
                                            </FormControl>
                                            <FormMessage />
                                        </FormItem>
                                    )}
                                />
                                <FormField
                                    control={form.control}
                                    name="vendor_alt_mobile"
                                    render={({ field }) => (
                                        <FormItem>
                                            <FormLabel className="flex">Alternate Phone</FormLabel>
                                            <FormControl>
                                                <Input type="number" placeholder="Alternate Contact No (optional)" {...field}
                                                    value={field.value ?? ""}
                                                    onChange={(e) => field.onChange(e.target.value === "" ? undefined : e.target.value)}
                                                 />
                                            </FormControl>
                                            <FormMessage />
                                        </FormItem>
                                    )}
                                />
                                <FormField
                                    control={form.control}
                                    name="vendor_email"
                                    render={({ field }) => (
                                        <FormItem>
                                            <FormLabel>Email</FormLabel>
                                            <FormControl>
                                                <Input placeholder="Enter Email ID" {...field}
                                                onChange={(e) => field.onChange(e.target.value === "" ? undefined : e)} 
                                                 />
                                            </FormControl>
                                            <FormMessage />
                                        </FormItem>
                                    )}
                                />
                                <p className="text-sky-600 font-semibold pb-2">Vendor Payee</p>
                                <VendorPayeeSection
                                    choice={payeeChoice}
                                    vendorName={form.watch("vendor_name")}
                                    vendorPan={form.watch("vendor_pan")}
                                    disabled={createVendorAndAddressLoading}
                                />
                                <div className="flex space-x-2 items-center justify-end">
                                    {(createVendorAndAddressLoading) ? (<ButtonLoading />) : (
                                        <>
                                            <Button type="button" variant="secondary" className="flex items-center gap-1" onClick={() => resetForm()}>
                                                <ListRestart className="h-4 w-4" />
                                                Reset</Button>
                                            <Button type="submit" className="flex items-center gap-1">
                                                <ListChecks className="h-4 w-4" />
                                                {promotingVendor ? "Promote" : "Submit"}</Button>
                                        </>
                                    )}
                                </div>
                                {!navigation && (
                                    <SheetClose asChild><Button id="sheetClose" className="w-0 h-0 invisible"></Button></SheetClose>
                                )}
                            </form>
                        </Form>
                    </>
                )}
            </div>
        </>
    )
}
